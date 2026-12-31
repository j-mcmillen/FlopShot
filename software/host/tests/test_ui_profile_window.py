"""The window of the unit profiles (ui/profile_window.py, issue #427): with a fake app, and
with the real core and the simulated controller. The store is a ``QSettings`` on a temporary
file. ``sim_setup`` fails if the controller gets an arm command."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from integration_rig import crash, session_folder, shoot, start_app
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from test_core_safety import is_arm_command
from test_ui_end_to_end import EndToEnd
from ui_rig import UiRig, process_events

from flopshot.cameras.test_layer import EXPOSURE_UNIT
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import SessionParams
from flopshot.core.core import setting_ranges
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.sim import settings as cfg
from flopshot.ui import profile_window as pw
from flopshot.ui import profiles as pr
from flopshot.ui.preferences import save_learn_offset
from flopshot.ui.profiles import UnitProfile

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

RANGES = setting_ranges(cfg.ranges())


@pytest.fixture
def questions(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each confirmation gets the answer "Yes"; the texts of the questions."""
    texts: list[str] = []

    def answer(box: QMessageBox) -> bool:
        texts.append(box.text())
        return True

    monkeypatch.setattr(pw, "run_confirm_box", answer)
    return texts


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def arm(state: str = "idle", *, armed: bool = False, unconfirmed: bool = False) -> out.ArmState:
    return out.ArmState(0, armed, state, state, can_arm=True, unconfirmed=unconfirmed)


def link(ready: bool = True, fw: str = "0.6.1") -> out.LinkStatus:
    return out.LinkStatus(0, ready, ready, "link", {"fw": fw, "proto": 4} if ready else None)


def settings(**changes: Any) -> out.ControllerSettings:
    return out.ControllerSettings(0, {**cfg.default_settings(), **changes}, RANGES, "")


def answer_read(rig: UiRig, **changes: Any) -> out.ControllerSettings:
    """The answer of the core to the last ``ReadSettings``."""
    request = commands(rig, cmd.ReadSettings)[-1].request
    return dataclasses.replace(settings(**changes), request=request)


def camera(name: str, connected: bool = True) -> out.CameraStatus:
    return out.CameraStatus(0, name, connected, "trigger", "camera")  # type: ignore[arg-type]


def store_profile(rig: UiRig, *, active: bool = True, **values: Any) -> UnitProfile:
    profile = UnitProfile(
        "Unit 1", {**cfg.default_settings(), **values}, {"a": {"gain": 3}, "b": {"gain": 0}}
    )
    pr.save_profile(rig.store, profile)
    if active:
        pr.set_active(rig.store, "Unit 1")
    return profile


def start(rig: UiRig, *events: Any) -> None:
    rig.start()
    rig.emit(link(), arm(), *events)


def commands(rig: UiRig, kind: type) -> list[Any]:
    return [c for c in rig.fake_app.commands if isinstance(c, kind)]


def rows(window: pw.ProfileWindow) -> dict[str, list[tuple[str, ...]]]:
    """The groups of the window in their order, with their rows."""
    found: dict[str, list[tuple[str, ...]]] = {}
    for i in range(window.tree.topLevelItemCount()):
        top = window.tree.topLevelItem(i)
        assert top is not None
        found[top.text(0)] = [
            tuple(top.child(k).text(c) for c in range(4)) for k in range(top.childCount())
        ]
    return found


def shown(rig: UiRig) -> pw.ProfileWindow | None:
    window = rig.window.profiles.window
    return window if window is not None and window.isVisible() else None


# ----- with the fake app -----------------------------------------------------------------------


def test_without_an_active_profile_nothing_is_read_and_no_window_opens(rig: UiRig) -> None:
    store_profile(rig, active=False, flash_count=4)
    start(rig, camera("a"), settings())
    assert shown(rig) is None and commands(rig, cmd.ReadSettings) == []


def test_the_session_start_shows_the_differences_and_sends_nothing(rig: UiRig) -> None:
    store_profile(rig, flash_count=8, flash_period_us=1750, lockout_ms=700)
    start(rig)
    assert len(commands(rig, cmd.ReadSettings)) == 1
    rig.emit(settings(flash_count=3, flash_period_us=1500), camera("a"), camera("b"))
    window = shown(rig)
    assert window is not None
    found = rows(window)
    assert list(found) == ["STROBE", "Other controller settings", "Camera A"]
    assert [r[:3] for r in found["STROBE"]] == [
        ("flash_count", "3", "8"),
        ("flash_period_us", "1500", "1750"),
    ]
    assert found["Other controller settings"][0][:3] == ("lockout_ms", "500", "700")
    assert found["Camera A"][0][:3] == ("gain", "0.0", "3")
    assert "4 differences" in window.summary.text()
    assert commands(rig, cmd.ApplySettings) == commands(rig, cmd.SetCameraControls) == []
    assert any("Nothing is sent before" in m for m in rig.window.messages.entries())
    # The same session: a later change does not open the window again.
    window.close()
    rig.emit(settings(flash_count=5), camera("a"))
    assert shown(rig) is None


def test_no_difference_gives_a_message_only(rig: UiRig) -> None:
    store_profile(rig)
    rig.start()
    rig.fake_app.settings["a"]["gain"] = 3.0
    rig.emit(link(), arm(), settings(), camera("a"), camera("b"))
    assert shown(rig) is None
    assert any("has the values of the unit profile" in m for m in rig.window.messages.entries())


def test_a_camera_that_connects_later_is_compared_too(rig: UiRig) -> None:
    store_profile(rig)
    start(rig, settings())
    assert shown(rig) is None
    rig.emit(camera("a"))
    window = shown(rig)
    assert window is not None and list(rows(window)) == ["Camera A"]
    assert "camera B" in window.summary.text()  # not compared yet


def test_a_lost_link_reads_again(rig: UiRig) -> None:
    store_profile(rig, flash_count=4)
    start(rig, link(False), link())
    assert len(commands(rig, cmd.ReadSettings)) == 2


def test_apply_after_the_confirmation(rig: UiRig, questions: list[str]) -> None:
    store_profile(rig, flash_count=4, lockout_ms=700, flash_delay_us=-1)
    start(rig, settings(), camera("a"), camera("b"))
    window = shown(rig)
    assert window is not None
    assert "not sent: -1 is out of the range" in rows(window)["STROBE"][1][3]
    window.apply_button.click()
    (question,) = questions
    # The strobe values are first, in their own group, and the blocked value is named.
    assert question.index("STROBE:") < question.index("flash_count: 8 -> 4")
    assert question.index("flash_count: 8 -> 4") < question.index("Other controller settings:")
    assert "Not sent (refer to the notes): flash_delay_us." in question
    (sent,) = commands(rig, cmd.ApplySettings)
    assert sent.values == {"flash_count": 4, "lockout_ms": 700}
    assert commands(rig, cmd.SetCameraControls) == []  # after the controller values
    assert not window.apply_button.isEnabled()
    rig.emit(
        settings(flash_count=4),
        out.SettingsApplied(
            0,
            False,
            "",
            (
                out.SettingOutcome("flash_count", 4, "set"),
                out.SettingOutcome("lockout_ms", 700, "refused", "Refused: no."),
            ),
        ),
    )
    (controls,) = commands(rig, cmd.SetCameraControls)
    assert (controls.camera, controls.controls) == ("a", {"gain": 3.0})
    found = rows(window)
    assert [r[0] for r in found["STROBE"]] == ["flash_delay_us"]
    assert found["Other controller settings"][0][3] == "refused: Refused: no."
    assert any("1 not applied: lockout_ms" in m for m in rig.window.messages.entries())
    rig.fake_app.settings["a"]["gain"] = 3.0
    rig.emit(camera("a"))
    assert "Camera A" not in rows(window)
    assert any("Camera A has the new values: gain" in m for m in rig.window.messages.entries())


def test_a_camera_that_does_not_take_a_value_is_reported(rig: UiRig, questions: list[str]) -> None:
    store_profile(rig)
    start(rig, settings(), camera("a"), camera("b"))
    window = shown(rig)
    assert window is not None
    window.apply_button.click()
    assert len(commands(rig, cmd.SetCameraControls)) == 1
    assert commands(rig, cmd.ApplySettings) == []
    rig.window.profiles._check_cameras()  # the time for the camera ended
    assert "the camera gives 0.0 after the change" in rows(window)["Camera A"][0][3]


@pytest.mark.parametrize(
    "state",
    [
        arm("armed", armed=True),
        arm("bench", armed=True),
        arm("stopped", unconfirmed=True),
        arm("armed", armed=True, unconfirmed=True),
    ],
)
def test_an_armed_strobe_refuses_the_apply(
    rig: UiRig, questions: list[str], state: out.ArmState
) -> None:
    store_profile(rig, flash_count=4)
    start(rig, settings())
    window = shown(rig)
    assert window is not None and window.apply_button.isEnabled()
    found = rig.window.profiles.differences()
    rig.emit(state)
    assert not window.apply_button.isEnabled()
    text = pw.ARMED_TEXT if state.state != "stopped" else pw.UNCONFIRMED_TEXT
    assert text in window.summary.text()
    window.ask_apply()  # also not without the button
    assert questions == [] and window.status.text() == text
    assert not rig.window.profiles.apply(found)
    assert commands(rig, cmd.ApplySettings) == []


def test_an_arm_while_the_question_is_open_sends_nothing(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_profile(rig, flash_count=4)
    start(rig, settings())
    window = shown(rig)
    assert window is not None

    def answer(_box: QMessageBox) -> bool:
        rig.emit(arm("armed", armed=True))
        return True

    monkeypatch.setattr(pw, "run_confirm_box", answer)
    window.apply_button.click()
    assert commands(rig, cmd.ApplySettings) == []
    assert window.status.text() == pw.ARMED_TEXT


def test_values_that_change_while_the_question_is_open_are_not_sent(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_profile(rig, flash_count=4)
    start(rig, settings())
    window = shown(rig)
    assert window is not None
    monkeypatch.setattr(pw, "run_confirm_box", lambda _b: rig.emit(settings(lockout_ms=9)) or True)
    window.apply_button.click()
    assert commands(rig, cmd.ApplySettings) == []
    assert "The values changed" in window.status.text()


def test_no_is_the_default_answer(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    store_profile(rig, flash_count=4)
    start(rig, settings())
    window = shown(rig)
    assert window is not None
    boxes: list[tuple[str, str]] = []

    def answer(box: QMessageBox) -> bool:
        no = box.button(QMessageBox.StandardButton.No)
        assert box.defaultButton() is no and box.escapeButton() is no
        boxes.append((box.button(QMessageBox.StandardButton.Yes).text(), no.text()))
        return False

    monkeypatch.setattr(pw, "run_confirm_box", answer)
    window.apply_button.click()
    assert boxes == [("Yes", "No")]  # no mnemonic: no key gives "Yes"
    assert commands(rig, cmd.ApplySettings) == [] and "Cancelled" in window.status.text()


def test_a_refusal_of_the_core_stops_the_cameras_too(rig: UiRig, questions: list[str]) -> None:
    store_profile(rig, flash_count=4)
    start(rig, settings(), camera("a"))
    window = shown(rig)
    assert window is not None
    window.apply_button.click()
    outcome = out.SettingOutcome("flash_count", 4, "not_sent", "armed now")
    rig.emit(out.SettingsApplied(0, False, "armed now", (outcome,)))
    assert commands(rig, cmd.SetCameraControls) == []
    found = rows(window)
    assert found["STROBE"][0][3] == "not sent: armed now"
    assert found["Camera A"][0][3].startswith("not sent")


def test_save_select_and_delete(rig: UiRig, questions: list[str]) -> None:
    start(rig, camera("a"))
    rig.window.profile_action.trigger()
    window = shown(rig)
    assert window is not None
    window.ask_name = lambda: "Bay 2"  # type: ignore[method-assign]
    window.save_button.click()
    # The controller settings are read again first: the values are those of the controller.
    assert len(commands(rig, cmd.ReadSettings)) == 1 and pr.profile_names(rig.store) == []
    rig.emit(answer_read(rig, flash_count=5))
    saved = pr.load_profile(rig.store, "Bay 2")
    assert dict(saved.controller) == {**cfg.default_settings(), "flash_count": 5}
    assert dict(saved.cameras["a"]) == {"exposure": -8.0, "gain": 0.0}
    assert dict(saved.cameras["b"]) == {}  # not connected
    assert pr.active_name(rig.store) == "Bay 2" and window.combo.currentText() == "Bay 2"
    # A second save asks, and it keeps the values of a camera that is not connected now.
    rig.emit(camera("a", False))
    rig.fake_app.settings["a"]["gain"] = 9.0
    window.save_button.click()
    assert "Replace" in questions[-1]
    rig.emit(answer_read(rig, flash_count=6))
    saved = pr.load_profile(rig.store, "Bay 2")
    assert saved.controller["flash_count"] == 6 and saved.cameras["a"]["gain"] == 0.0
    # Select "no profile", then the profile again.
    window.combo.setCurrentIndex(0)
    window.combo.activated.emit(0)
    assert pr.active_name(rig.store) is None and not window.delete_button.isEnabled()
    window.combo.activated.emit(1)
    assert pr.active_name(rig.store) == "Bay 2"
    window.delete_button.click()
    assert "Delete" in questions[-1]
    assert pr.profile_names(rig.store) == [] and pr.active_name(rig.store) is None
    assert commands(rig, cmd.ApplySettings) == []


def test_a_save_without_an_answer_of_the_controller_saves_nothing_later(rig: UiRig) -> None:
    start(rig)
    control = rig.window.profiles
    assert control.save_present("Bay 2")
    control._save_not_done()  # the time ended
    rig.emit(answer_read(rig))
    assert pr.profile_names(rig.store) == []
    assert not control.save_present("a/b")


def test_a_damaged_profile_is_reported(rig: UiRig) -> None:
    store_profile(rig)
    text = str(rig.store.value("profile/Unit 1")).replace("lockout_ms", "arm")
    rig.store.setValue("profile/Unit 1", text)
    start(rig, settings())
    assert shown(rig) is None and commands(rig, cmd.ReadSettings) == []
    assert any("not permitted: arm" in m for m in rig.window.messages.entries())


def test_the_defaults_of_the_firmware(rig: UiRig, questions: list[str]) -> None:
    store_profile(rig, flash_count=4)
    rig.start()
    rig.emit(link(fw="0.6.0"), arm())
    rig.window.profiles.show_window()
    window = shown(rig)
    assert window is not None
    window.defaults_button.click()
    values = {**cfg.default_settings(4), "mic_blank_after_us": 1500, "flash_count": 5}
    del values["mic_blank"]
    rig.emit(out.ControllerSettings(0, values, RANGES, ""))
    assert "Defaults of firmware 0.6.0" in window.summary.text()
    assert [r[:3] for r in rows(window)["STROBE"]] == [
        ("flash_count", "5", "3"),
        ("flash_period_us", "1750", "1500"),
    ]
    window.apply_button.click()
    (sent,) = commands(rig, cmd.ApplySettings)
    assert sent.values == {"flash_count": 3, "flash_period_us": 1500}
    assert pr.active_name(rig.store) == "Unit 1"  # the active profile does not change
    # A version that the app does not know: no guess.
    rig.emit(link(fw="0.7.1"))
    window.defaults_button.click()
    assert "not known" in window.status.text()


def test_the_window_without_a_session(rig: UiRig) -> None:
    store_profile(rig)
    rig.window.profiles.use_active()  # as at the start of the app
    rig.window.profiles.show_window()
    window = shown(rig)
    assert window is not None
    assert pw.NO_SESSION_TEXT in window.summary.text()
    for button in (window.apply_button, window.save_button, window.read_button):
        assert not button.isEnabled()


# ----- the review of pull request #467 --------------------------------------------------------


def press(key: Qt.Key) -> None:
    """The key goes to the widget that has the focus, as the platform gives it."""
    widget = QApplication.focusWidget() or QApplication.activeWindow()
    assert widget is not None
    QTest.keyClick(widget, key)
    process_events()


def test_the_window_of_the_session_start_does_not_take_the_keys(rig: UiRig) -> None:
    """Finding 1: the key R selected the profile "Range" and did not arm."""
    for name in ("Mat", "Range", "Bay"):
        pr.save_profile(rig.store, UnitProfile(name, cfg.default_settings()))
    store_profile(rig, flash_count=4)
    start(rig, settings(), camera("a"), camera("b"))
    window = shown(rig)
    assert window is not None
    assert QApplication.activeWindow() is rig.window
    assert window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    press(Qt.Key.Key_M)
    press(Qt.Key.Key_R)
    assert pr.active_name(rig.store) == "Unit 1"
    assert len(commands(rig, cmd.Ready)) == 1  # the main window has the key R
    # The user opens it: it is the active window, but the profile list does not get the keys.
    rig.window.profile_action.trigger()
    process_events()
    assert QApplication.activeWindow() is window
    assert QApplication.focusWidget() is window.tree
    for key in (Qt.Key.Key_R, Qt.Key.Key_M, Qt.Key.Key_B):
        press(key)
    assert pr.active_name(rig.store) == "Unit 1"


def test_the_window_does_not_take_the_keys_when_no_window_is_active_yet(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start-session window is just closed, and the main window is not active yet: the
    window of the profile became the active one, and it got the key R."""
    store_profile(rig, flash_count=4)

    class NoActiveWindow:
        activeWindow = staticmethod(lambda: None)  # noqa: N815 (Qt name)
        applicationState = staticmethod(QApplication.applicationState)  # noqa: N815 (Qt name)

    with monkeypatch.context() as patch:
        patch.setattr(pw, "QApplication", NoActiveWindow)
        start(rig, settings())
    window = shown(rig)
    assert window is not None
    for _ in range(10):
        process_events()
        QTest.qWait(20)
    assert QApplication.activeWindow() is rig.window


def test_the_confirmation_names_the_profile(rig: UiRig, questions: list[str]) -> None:
    store_profile(rig, flash_count=4)
    start(rig, settings())
    window = shown(rig)
    assert window is not None
    window.apply_button.click()
    assert questions[-1].startswith("The unit profile: Unit 1\n")
    rig.emit(settings(flash_count=4), out.SettingsApplied(0, True, ""))
    window.defaults_button.click()
    window.apply_button.click()
    assert questions[-1].startswith("The firmware defaults: Defaults of firmware 0.6.1\n")


def lost_apply(rig: UiRig) -> pw.ProfileWindow:
    """An apply: one value set, one without an answer, and no final ``get``."""
    store_profile(rig, flash_count=4, lockout_ms=700)
    start(rig, settings())
    window = shown(rig)
    assert window is not None
    window.apply_button.click()
    rig.emit(
        link(False),
        out.SettingsApplied(
            0,
            False,
            "No answer to 'set lockout_ms 700'",
            (
                out.SettingOutcome("flash_count", 4, "set"),
                out.SettingOutcome("lockout_ms", 700, "not_known", "The controller possibly ..."),
            ),
            values_known=False,
        ),
    )
    return window


def test_after_a_lost_link_the_values_are_not_known_and_read_again(
    rig: UiRig, questions: list[str]
) -> None:
    """Findings 3 and 6."""
    window = lost_apply(rig)
    found = rows(window)
    assert found["STROBE"][0][:3] == ("flash_count", "not known", "4")
    lockout = found["Other controller settings"][0]
    assert lockout == ("lockout_ms", "not known", "700", "not known: The controller possibly ...")
    assert pw.NOT_READ_TEXT in window.summary.text()
    assert not window.apply_button.isEnabled()
    window.ask_apply()
    assert len(questions) == 1 and len(commands(rig, cmd.ApplySettings)) == 1
    n = len(commands(rig, cmd.ReadSettings))
    rig.emit(link())
    assert len(commands(rig, cmd.ReadSettings)) == n + 1
    rig.emit(answer_read(rig, flash_count=4))
    found = rows(window)
    assert "STROBE" not in found  # the controller has it
    assert found["Other controller settings"] == [("lockout_ms", "500", "700", "not applied")]
    assert window.apply_button.isEnabled()


def test_a_ready_link_reads_again_at_once(rig: UiRig, questions: list[str]) -> None:
    """The controller restarted, but the port stayed open: no new link status comes."""
    store_profile(rig, flash_count=4)
    start(rig, settings())
    window = shown(rig)
    assert window is not None
    window.apply_button.click()
    n = len(commands(rig, cmd.ReadSettings))
    outcome = out.SettingOutcome("flash_count", 4, "not_known", "restart")
    rig.emit(out.SettingsApplied(0, False, "restart", (outcome,), values_known=False))
    assert len(commands(rig, cmd.ReadSettings)) == n + 1


def test_a_later_camera_is_compared_with_the_active_profile(rig: UiRig) -> None:
    """Finding 7: the window shows the firmware defaults when the camera connects."""
    store_profile(rig)
    start(rig, settings())
    rig.window.profiles.show_window()
    window = shown(rig)
    assert window is not None
    window.defaults_button.click()
    window.close()
    rig.emit(camera("a"))
    assert shown(rig) is window
    (text,) = [m for m in rig.window.messages.entries() if "1 difference between" in m]
    assert "'Unit 1'" in text and pw.SHOWS_DEFAULTS_TEXT in text
    assert "Defaults of firmware" in window.summary.text()  # the reference does not change
    window.read_button.click()
    assert [r[:3] for r in rows(window)["Camera A"]] == [("gain", "0.0", "3")]


def test_the_save_uses_the_answer_to_its_own_read(rig: UiRig) -> None:
    """Finding 8: two changes were in the queue before the save."""
    start(rig)
    assert rig.window.profiles.save_present("Bay 2")
    rig.emit(settings(flash_count=4))
    assert pr.profile_names(rig.store) == []
    rig.emit(settings(flash_count=4, flash_period_us=2000))
    assert pr.profile_names(rig.store) == []
    rig.emit(answer_read(rig, flash_count=4, flash_period_us=2000))
    saved = pr.load_profile(rig.store, "Bay 2")
    assert (saved.controller["flash_count"], saved.controller["flash_period_us"]) == (4, 2000)


def test_a_second_apply_during_the_first_one_is_refused(rig: UiRig, questions: list[str]) -> None:
    """Finding 10."""
    store_profile(rig, flash_count=4)
    start(rig, settings())
    control = rig.window.profiles
    found = control.differences()
    assert control.apply(found)
    assert not control.apply(found)
    assert len(commands(rig, cmd.ApplySettings)) == 1
    rig.emit(out.SettingsApplied(0, False, "", (out.SettingOutcome("flash_count", 4, "refused"),)))
    assert control.apply(found)  # after the answer it operates again


# ----- with the core and the simulated controller ----------------------------------------------


@pytest.fixture
def sim_app(tmp_path: Path, sim_setup: SimSetup) -> Iterator[EndToEnd]:
    app = EndToEnd(tmp_path, sim_setup)
    try:
        yield app
    finally:
        app.close()


def end_session(app: EndToEnd) -> None:
    app.window.end_session()
    assert app.proxy.wait_worker(60.0)
    app.wait(lambda: app.proxy.state == "none", what="session ended")


def test_the_values_are_back_after_a_power_cycle_between_two_sessions(
    sim_app: EndToEnd, questions: list[str]
) -> None:
    """The main scenario of issue #427."""
    app, control = sim_app, sim_app.window.profiles
    wanted: dict[str, Any] = {
        "flash_count": 5,
        "flash_period_us": 2500,
        "flash_width_us": 20,
        "radar_threshold": 8.25,
        "lockout_ms": 300,
        "camera_sync": "delay",
        "watch_flash_width_us": 9,
    }
    # Session 1: adjust the values, save them.
    app.start_from_the_dialog("one")
    for name, value in wanted.items():
        app.proxy.command(cmd.ChangeSetting(name, value))
    app.proxy.command(cmd.SetCameraControls("a", {"exposure": -5.0, "gain": 7.0}))
    app.wait(
        lambda: (
            all(app.ctl.settings[n] == v for n, v in wanted.items())
            and app.proxy.camera_settings("a").get("gain") == 7.0
        ),
        what="the adjusted values",
    )
    assert control.save_present("Unit 1")
    app.wait(lambda: pr.active_name(app.store) == "Unit 1", what="the profile is saved")
    end_session(app)

    # The power cycle: the controller has the defaults of firmware 0.6.0 for the flashes.
    app.sim.server.restart()
    app.ctl.settings.update(cfg.OLD_PATTERN)
    app.proxy.command(cmd.SetCameraControls("a", {"gain": 0.0}))  # no session: not sent
    app.sim.layers["a"]._controls.update({"gain": 0.0})
    before = dict(app.ctl.settings)

    # Session 2: the differences are shown, nothing is sent.
    app.start_from_the_dialog("two")
    app.wait(lambda: control.window is not None and control.window.isVisible(), what="the window")
    app.wait(lambda: control.not_compared() == [], what="all parts compared")
    window = control.window
    assert window is not None
    found = rows(window)
    assert list(found)[0] == "STROBE"
    assert ("flash_count", "3", "5") in [r[:3] for r in found["STROBE"]]
    assert ("flash_period_us", "1500", "2500") in [r[:3] for r in found["STROBE"]]
    assert {r[0] for r in found["Other controller settings"]} == {
        "radar_threshold",
        "lockout_ms",
        "camera_sync",
    }
    assert "gain" in [r[0] for r in found["Camera A"]]
    app.settle(0.3)
    assert app.ctl.settings == before
    assert not [line for line in app.sent() if line.startswith("set ")]

    # The confirmation: the values are back.
    n = len(app.ctl.lines_received)
    window.apply_button.click()
    app.wait(lambda: control.differences() == [], what="no differences")
    assert len(questions) == 1
    assert all(app.ctl.settings[n] == v for n, v in wanted.items())
    assert app.proxy.camera_settings("a")["gain"] == 7.0
    # Only 'set' (and 'get') went, and the controller is not armed.
    lines = [line.split(" ", 1)[-1] for line in app.ctl.lines_received[n:]]
    words = {line.split()[0] for line in lines}
    assert "set" in words and words <= {"set", "get", "clock"}
    assert not app.ctl.armed and app.arm.state == "idle"

    # A restart in this session: the core sends the applied values again (design 7.2).
    app.sim.server.restart()
    app.wait(
        lambda: all(app.ctl.settings[n] == v for n, v in wanted.items() if "watch" not in n),
        what="the values after the restart",
    )


def test_the_defaults_with_the_simulated_controller(
    sim_app: EndToEnd, questions: list[str]
) -> None:
    app, control = sim_app, sim_app.window.profiles
    app.start_from_the_dialog()
    app.proxy.command(cmd.ChangeSetting("flash_count", 16))
    app.proxy.command(cmd.ChangeSetting("flash_period_us", 30_000))
    app.wait(lambda: app.ctl.settings["flash_period_us"] == 30_000, what="changed")
    control.show_window()
    assert control.window is not None
    control.window.defaults_button.click()
    app.wait(lambda: control.window.apply_button.isEnabled(), what="differences")
    control.window.apply_button.click()
    app.wait(lambda: app.ctl.settings == cfg.default_settings(), what="defaults")
    assert pr.profile_names(app.store) == []


@pytest.mark.parametrize("same", [False, True])
def test_a_continued_session_compares_the_profile_too(
    tmp_path: Path, arm_sim_setup: SimSetup, questions: list[str], same: bool
) -> None:
    """Issue #428: the core compares the controller with the earlier part of the session, and
    the control compares it with the active profile. The two messages are true together, and no
    value goes without the confirmation. ``same``: the controller has the profile values."""
    sim = arm_sim_setup
    sim.server.controller.settings.update(flash_count=4, lockout_ms=700)
    first, events = start_app(tmp_path, sim)
    sim.server.controller.test_ready()
    shoot(first, events, [1])
    crash(first)
    sim.server.restart()  # the default settings
    folder = session_folder(tmp_path)
    app = EndToEnd(tmp_path, sim)
    try:
        wanted = {"flash_count": 8 if same else 4}
        pr.save_profile(app.store, UnitProfile("Unit 1", wanted))
        pr.set_active(app.store, "Unit 1")
        params = SessionParams("again", tmp_path, continue_folder=folder)
        assert app.window.start_with(params, app.window.prefs)
        app.folder = folder

        def told(part: str) -> list[str]:
            return [m for m in app.window.messages.entries() if part in m]

        control = app.window.profiles
        app.wait(lambda: bool(told("earlier part of this session")), what="the core compares")
        app.wait(lambda: "controller" not in control._to_compare and control.values, what="it")
        (core,) = told("earlier part of this session")
        assert "flash_count 4 -> 8" in core and "The app did not change them" in core
        if same:
            assert told("The controller has the values of the unit profile 'Unit 1'")
            assert control.window is None
        else:
            assert told("1 difference between the unit profile 'Unit 1' and the present values")
            assert control.window is not None and control.window.isVisible()
            assert [r[:3] for r in rows(control.window)["STROBE"]] == [("flash_count", "8", "4")]
        app.settle(0.3)
        assert app.ctl.settings["flash_count"] == 8 and app.ctl.settings["lockout_ms"] == 500
        if not same:
            app.wait(lambda: control.refusal() == "", what="the stop is confirmed")
            assert control.window is not None
            control.window.apply_button.click()
            app.wait(lambda: app.ctl.settings["flash_count"] == 4, what="the value")
            assert app.ctl.settings["lockout_ms"] == 500  # only the profile, not the earlier part
        end_session(app)
    finally:
        app.close()


def test_the_profile_window_and_the_reference_panel(rig: UiRig, questions: list[str]) -> None:
    """Capture mode (issue #140): the two do not take the keys of each other, and the profile
    operates in the two modes."""
    store_profile(rig, flash_count=4)
    start(rig, settings())
    window, panel = shown(rig), rig.window.reference_panel
    assert window is not None and rig.window.capture_mode
    rig.window.last_number = 1
    rig.window.profile_action.trigger()
    process_events()
    assert QApplication.focusWidget() is window.tree
    QTest.keyClick(window.tree, Qt.Key.Key_D)
    process_events()
    assert panel.isHidden()  # the key of the profile window does not open the panel
    rig.window.open_reference_panel()
    process_events()
    assert not panel.isHidden() and window.isVisible()
    field = panel.fields.edits["ball_speed"]
    QTest.keyClicks(field, "61")
    assert field.text() == "61" and commands(rig, cmd.ApplySettings) == []
    rig.emit(settings(flash_count=5))  # the window shows new values: the typed text stays
    assert field.text() == "61" and rows(window)["STROBE"][0][:3] == ("flash_count", "5", "4")
    window.apply_button.click()
    assert len(commands(rig, cmd.ApplySettings)) == 1 and field.text() == "61"


@pytest.mark.parametrize("mode", ["capture", "opengolfsim"])
def test_the_profile_operates_in_each_mode(
    sim_app: EndToEnd, questions: list[str], mode: str
) -> None:
    app, control = sim_app, sim_app.window.profiles
    pr.save_profile(app.store, UnitProfile("Unit 1", {"flash_count": 4}))
    pr.set_active(app.store, "Unit 1")
    app.start_from_the_dialog()
    app.window.on_mode_selected(mode)
    app.wait(lambda: app.proxy.mode == mode, what="the mode")
    app.wait(lambda: len(control.differences()) == 1, what="the difference")
    assert control.window is not None
    control.window.apply_button.click()
    app.wait(lambda: app.ctl.settings["flash_count"] == 4, what="the value")


def test_an_armed_controller_gets_no_set(
    tmp_path: Path, arm_sim_setup: SimSetup, questions: list[str]
) -> None:
    app = EndToEnd(tmp_path, arm_sim_setup)
    try:
        profile = UnitProfile("Unit 1", {**cfg.default_settings(), "flash_count": 4})
        pr.save_profile(app.store, profile)
        pr.set_active(app.store, "Unit 1")
        app.start_from_the_dialog()
        control = app.window.profiles
        app.wait(lambda: control.window is not None, what="the window")
        assert app.arm_lines() == []  # the start does not arm
        assert control.window is not None
        control.window.close()
        app.window.activateWindow()
        process_events()
        app.arm_with_r()
        assert not control.window.apply_button.isEnabled()
        # Around the window: the core refuses it too.
        answers: list[Any] = []
        app.proxy.events.settings_applied.connect(answers.append)
        app.proxy.command(cmd.ApplySettings({"flash_count": 4}))
        app.wait(lambda: bool(answers), what="the answer")
        assert not answers[0].ok and "armed" in answers[0].text
        assert app.ctl.settings["flash_count"] == 8
        assert "set flash_count 4" not in app.sent()
        assert [line for line in app.arm_lines() if not is_arm_command(line)] == []
    finally:
        app.close()


@pytest.mark.parametrize("name", ["flash_count", "cal_flash_count"])
def test_an_extension_by_a_key_does_not_let_the_values_go(
    tmp_path: Path, arm_sim_setup: SimSetup, questions: list[str], name: str
) -> None:
    """Protocol 5 (issue #50): a key of the main window extends the arm. Before and after the
    extension, the values of a profile do not go. After Stop they go, and nothing arms."""
    app = EndToEnd(tmp_path, arm_sim_setup)
    try:
        pr.save_profile(app.store, UnitProfile("Unit 1", {name: 4}))
        app.start_from_the_dialog()
        control = app.window.profiles
        control.select("Unit 1")
        assert control.read()
        app.wait(lambda: len(control.differences()) == 1, what="the difference")
        found = control.differences()
        app.arm_with_r()
        n = len(app.arm_lines())
        app.key(Qt.Key.Key_C)  # the extension, then the club
        answers: list[Any] = []
        app.proxy.events.settings_applied.connect(answers.append)
        app.proxy.command(cmd.ApplySettings({name: 4}))  # around the window
        app.wait(lambda: bool(answers), what="the answer")
        app.wait(lambda: len(app.arm_lines()) > n, what="the extension")
        assert app.arm_lines()[n:] == ["ready extend 300"]
        assert not answers[0].ok and "armed" in answers[0].text
        app.settle(0.3)
        assert app.ctl.armed and not control.apply(found)
        assert f"set {name} 4" not in app.sent()
        app.key(Qt.Key.Key_Escape)
        app.wait(lambda: control.refusal() == "", what="not armed")
        assert control.apply(found)
        app.wait(lambda: app.ctl.settings[name] == 4, what="the value")
        app.settle(0.3)
        assert not app.ctl.armed and len(app.arm_lines()) == n + 1
    finally:
        app.close()


@pytest.mark.parametrize("proto", [5, 6])
def test_the_calibration_flashes_with_the_simulated_controller(
    tmp_path: Path, questions: list[str], proto: int
) -> None:
    """Protocol 6 (issue #132): the three values go in an order that the firmware permits, also
    back to the defaults. The naive order breaks the length of the sequence in one of the two
    directions. With protocol 5 the other values go and these do not."""
    cal = {"cal_flash_count": 5, "cal_flash_width_us": 30, "cal_flash_period_us": 100_000}
    sim = make_sim_setup(seed=11, proto=proto)
    try:
        app = EndToEnd(tmp_path, sim)
        try:
            before = dict(app.ctl.settings)
            pr.save_profile(app.store, UnitProfile("Unit 1", {"flash_count": 4, **cal}))
            pr.set_active(app.store, "Unit 1")
            app.start_from_the_dialog()
            control = app.window.profiles
            app.wait(lambda: control.window is not None and control.window.isVisible(), what="it")
            window = control.window
            assert window is not None
            found = rows(window)["STROBE"]
            assert [r[0] for r in found] == ["flash_count", *cal]
            answers: list[Any] = []
            app.proxy.events.settings_applied.connect(answers.append)
            window.apply_button.click()
            app.wait(lambda: bool(answers), what="the answer")
            assert answers[0].ok, answers[0]
            if proto == 5:
                assert all("not known by this controller" in r[3] for r in found[1:])
                assert app.ctl.settings == {**before, "flash_count": 4}
            else:
                assert [r[1:3] for r in found[1:]] == [("8", "5"), ("40", "30"), ("1500", "100000")]
                assert all(f"{n}" in questions[-1] for n in cal)
                assert app.ctl.settings == {**before, "flash_count": 4, **cal}
                window.defaults_button.click()
                app.wait(lambda: window.apply_button.isEnabled(), what="differences")
                window.apply_button.click()
                app.wait(lambda: len(answers) == 2, what="the second answer")
                assert answers[1].ok, answers[1]
                assert app.ctl.settings == cfg.default_settings(6)
            assert not [line for line in app.sent() if is_arm_command(line)]
        finally:
            app.close()
    finally:
        sim.close()


def test_a_restart_during_the_apply_shows_the_true_values(
    sim_app: EndToEnd, questions: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of pull request #467, finding 2: the window told that values were applied."""
    app, control = sim_app, sim_app.window.profiles
    wanted = {"mic_wait_ms": 60, "flash_count": 4, "radar_blocks": 5, "lockout_ms": 700}
    profile = UnitProfile("Unit 1", {**cfg.default_settings(), **wanted})
    pr.save_profile(app.store, profile)
    pr.set_active(app.store, "Unit 1")
    app.start_from_the_dialog()
    app.wait(lambda: len(control.differences()) == 4, what="the differences")
    before = dict(app.ctl.settings)  # the session values
    answers: list[Any] = []
    app.proxy.events.settings_applied.connect(answers.append)
    inner, sets = app.ctl.handle_line, []

    def handle_line(line: str) -> None:
        inner(line)
        if " set " in f" {line}":
            sets.append(line)
            if len(sets) == 2:
                app.sim.server.restart()

    monkeypatch.setattr(app.ctl, "handle_line", handle_line)
    assert control.window is not None
    control.window.apply_button.click()
    app.wait(lambda: bool(answers), what="the answer")
    assert {o.state for o in answers[0].outcomes} == {"not_known"}
    app.wait(lambda: not control.values_lost, what="the values are read again")
    app.settle(0.3)
    assert app.ctl.settings == before == control.values
    assert {d.name for d in control.differences()} == set(wanted)
    assert control.window.apply_button.isEnabled()


def test_the_exposure_of_the_profile_waits_for_the_new_flash_sequence(
    rig: UiRig, questions: list[str]
) -> None:
    """An exposure that is long enough only for the flash pattern of the profile is sent, and
    after the controller values."""
    profile = UnitProfile(
        "Unit 1", {**cfg.default_settings(), "flash_count": 1}, {"a": {"exposure": -8}}
    )
    pr.save_profile(rig.store, profile)
    pr.set_active(rig.store, "Unit 1")
    rig.start()
    rig.fake_app.settings["a"].update(exposure=-6.0, exposure_unit=EXPOSURE_UNIT)
    rig.emit(link(), arm(), settings(), camera("a"))
    window = shown(rig)
    assert window is not None
    assert all(not d.problem for d in rig.window.profiles.differences())
    window.apply_button.click()
    names = [type(c).__name__ for c in rig.fake_app.commands]
    assert "ApplySettings" in names and "SetCameraControls" not in names
    rig.emit(settings(flash_count=1), out.SettingsApplied(0, True, ""))
    (controls,) = commands(rig, cmd.SetCameraControls)
    assert controls.controls == {"exposure": -8.0}
    # With the 8 flashes of the controller only: too short, not sent.
    shorter = dataclasses.replace(profile, controller={})
    (found,) = pr.camera_differences(
        shorter, "a", rig.proxy.camera_settings("a"), cfg.default_settings()
    )
    assert "too short" in found.problem


def test_the_window_does_not_compare_a_setting_of_the_app(rig: UiRig) -> None:
    """Issue #527: with the cameras in stream mode the app sets ``camera_sync`` ``delay``. A profile
    with ``strobe`` does not open the window at each session start, but the user can read it."""
    own = {"camera_sync": out.AppSetting("delay", "The cameras are in stream mode.")}
    store_profile(rig)  # camera_sync strobe
    stream = dataclasses.replace(settings(camera_sync="delay"), app_settings=own)
    start(rig, stream)
    control = rig.window.profiles
    assert shown(rig) is None and control.differences() == []
    entries = rig.window.messages.entries()
    text = "camera_sync 'strobe' of the profile is not used in this session."
    assert any(text in m and "stream mode" in m for m in entries)
    rig.window.profile_action.trigger()
    window = shown(rig)
    assert window is not None and text in window.summary.text()

    # A save keeps the value of the profile; a new profile has no value.
    for name, value in (("Unit 1", "strobe"), ("Bay 2", None)):
        assert control.save_present(name)
        rig.emit(dataclasses.replace(answer_read(rig, camera_sync="delay"), app_settings=own))
        assert pr.load_profile(rig.store, name).controller.get("camera_sync") == value
    assert text not in window.summary.text()


@pytest.mark.parametrize("learn", [True, False])
def test_a_learned_distance_does_not_open_the_window(
    rig: UiRig, questions: list[str], learn: bool
) -> None:
    """Issue #546: the controller keeps a learned distance after the end of a session."""
    save_learn_offset(rig.store, learn)
    store_profile(rig, impact_offset_mm=50)
    start(rig, settings(impact_offset_mm=65))
    assert (shown(rig) is None) is learn
    text = "The app learns impact_offset_mm: the present value is 65, and the profile has 50."
    assert any(text in m for m in rig.window.messages.entries()) is learn
    # The user can still apply the value of the profile.
    rig.window.profile_action.trigger()
    window = shown(rig)
    assert window is not None
    assert [r[:3] for r in rows(window)["STROBE"]] == [("impact_offset_mm", "65", "50")]
    window.apply_button.click()
    assert commands(rig, cmd.ApplySettings)[-1].values == {"impact_offset_mm": 50}


def test_another_difference_still_opens_the_window(rig: UiRig) -> None:
    store_profile(rig, impact_offset_mm=50, club_auto=1)
    start(rig, settings(impact_offset_mm=65))
    window = shown(rig)
    assert window is not None
    assert [r[0] for r in rows(window)["STROBE"]] == ["club_auto", "impact_offset_mm"]
