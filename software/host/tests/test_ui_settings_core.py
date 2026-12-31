"""The sentences of the page Settings about "when does it take effect", "it stops the strobe" and
"not possible now", with the REAL core and the simulated controller (issue #599).

The page must not promise something that the core does not do. Each test shows the sentence of the
page before the click, pushes Apply, and then examines what the core and the controller did.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from ogs_server import SimOpenGolfSim
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_ui_end_to_end import EndToEnd

from flopshot.core import commands as cmd
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.sim.settings import SPEC_BY_NAME, ranges
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import settings_catalog as cat
from flopshot.ui import tee_settings as tee
from flopshot.ui.page_frame import Page
from flopshot.ui.settings_catalog import Applies, SectionKey
from flopshot.ui.settings_page import SettingsPage

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key


@pytest.fixture
def e2e(tmp_path: Path, arm_sim_setup: SimSetup) -> Iterator[EndToEnd]:
    rig = EndToEnd(tmp_path, arm_sim_setup)
    try:
        yield rig
    finally:
        rig.window.settings_page.discard()
        rig.close()
    assert not arm_sim_setup.server.controller.armed


def opened(e2e: EndToEnd, section: SectionKey = SectionKey.TRIGGER) -> SettingsPage:
    if not e2e.proxy.running:
        e2e.start_from_the_dialog()
    e2e.window.open_settings(section)
    page = e2e.window.settings_page
    e2e.wait(lambda: "flash_count" in page.controller.editors, what="the settings")
    return page


def apply(page: SettingsPage) -> None:
    assert page.bar.apply_button.isEnabled(), [c.when for c in page.changes()]
    page.bar.apply_button.click()


def edit(page: SettingsPage, name: str, value: object) -> None:
    editor = page.controller.editors[name]
    widget: Any = editor.widget
    if hasattr(widget, "setCurrentIndex"):
        widget.setCurrentIndex(editor._choice_index(value))
    else:
        widget.setValue(value)
    assert editor.changed() and editor.value() == value, name


def set_and_wait(e2e: EndToEnd, page: SettingsPage, name: str, value: object) -> None:
    edit(page, name, value)
    apply(page)
    e2e.wait(lambda: name not in page.controller.sent, what=f"the answer for {name}")


def another_value(name: str, value: Any) -> object:
    """A different value that the rules of the firmware permit together with the others."""
    if name in ("flash_period_us", "cal_flash_period_us", "club_flash_period_us"):
        return value + 100
    choices = ranges()[name]
    if isinstance(choices[0], str):
        return next(c for c in choices if c != value)
    low, high = choices
    step = 0.5 if SPEC_BY_NAME[name].kind is float else 1
    return value + step if value + step <= high else value - step


def by_user(e2e: EndToEnd, page: SettingsPage) -> list[str]:
    """The settings that the user can change on the page (not those that the app sets)."""
    return [n for n, e in page.controller.editors.items() if e.widget.isEnabled()]


#: What the controller answers to ``set`` for each kind of the page.
ANSWERS = {
    Applies.DETECTOR: "applies now",
    Applies.NEXT_SHOT: "from the next shot",
    Applies.AUTO_LIMIT: "from the next",
    Applies.NEXT_ARM: "from the next arm",
    Applies.CALIBRATION: "from the next command 'calframes'",
}


def test_each_setting_tells_what_the_controller_answers_and_while_armed_too(
    e2e: EndToEnd,
) -> None:
    page = opened(e2e)
    names = by_user(e2e, page)
    assert len(names) >= 30
    answers: dict[str, str] = {}
    e2e.proxy.events.controller_settings.connect(
        lambda event: (
            answers.update({event.text.split(maxsplit=1)[0]: event.text}) if event.text else None
        )
    )
    wrong: list[str] = []
    before = {n: page.controller.editors[n].present for n in names}
    for name in names:
        value = another_value(name, before[name])
        set_and_wait(e2e, page, name, value)
        if page.controller.editors[name].present != value:
            wrong.append(f"{name} {value}: {page.controller.rows[name].problem_label.text()}")
            page.discard()
            continue
        applies = cat.controller_text(name).applies
        if ANSWERS[applies] not in answers[name]:
            wrong.append(f"{name}: the page tells {applies}, the controller {answers[name]!r}")
        set_and_wait(e2e, page, name, before[name])
    assert not wrong, "\n".join(wrong)

    # Armed: the page blocks exactly what the controller refuses, and nothing stops the strobe.
    e2e.arm_with_r()
    for name in names:
        value = another_value(name, before[name])
        edit(page, name, value)
        blocked = page.controller.when(name).blocked
        note = page.controller.rows[name].note_label.text()
        assert (cat.ARMED_TEXT in note) is blocked, name
        assert page.bar.apply_button.isEnabled() is not blocked, name
        page.discard()
        # The command itself, also for a change that the page blocks.
        e2e.proxy.command(cmd.ChangeSetting(name, value))  # type: ignore[arg-type]
        lines = f"set {name} "
        e2e.wait(lambda n=name, v=value: _answered(page, n, v, e2e), what=f"answer {lines}")
        taken = e2e.ctl.settings[name] == value
        if taken is blocked:
            wrong.append(f"{name}: the page tells blocked={blocked}, the controller took={taken}")
        if taken:
            set_and_wait(e2e, page, name, before[name])
        assert e2e.ctl.armed, name
    assert wrong == [] and "stop" not in e2e.after("ready 300")


def test_firmware_0_14_0_takes_the_distance_only_while_the_strobe_is_not_armed(
    tmp_path: Path,
) -> None:
    """Protocol 10: the page tells the next arm and blocks the change while armed (issue #625)."""
    sim = make_sim_setup(seed=13, proto=10)
    rig = EndToEnd(tmp_path, sim)
    name = "impact_offset_mm"
    try:
        page = opened(rig, SectionKey.FLASHES)
        assert page.state.proto == 10
        edit(page, name, 60)
        note = page.controller.rows[name].note_label
        assert cat.APPLIES_TEXTS[Applies.NEXT_ARM] in note.text()
        page.discard()
        rig.arm_with_r()
        edit(page, name, 60)
        assert page.controller.when(name).blocked and cat.ARMED_TEXT in note.text()
        assert not page.bar.apply_button.isEnabled()
        rig.proxy.command(cmd.ChangeSetting(name, 60))
        rig.wait(lambda: _answered(page, name, 60, rig), what="the refusal")
        assert rig.ctl.settings[name] == 50 and rig.ctl.armed
    finally:
        rig.window.settings_page.discard()
        rig.close()
        sim.close()


def _answered(page: SettingsPage, name: str, value: object, e2e: EndToEnd) -> bool:
    if e2e.ctl.settings[name] == value:
        return page.controller.editors[name].present == value
    return any(f"setting {name}: " in entry for entry in e2e.window.messages.entries())


def test_the_trigger_switch_operates_for_the_next_shot_while_armed(e2e: EndToEnd) -> None:
    page = opened(e2e)
    e2e.arm_with_r()
    edit(page, "radar_enable", 0)
    assert "the next shot, also while" in page.controller.rows["radar_enable"].note_label.text()
    apply(page)
    e2e.wait(lambda: e2e.ctl.settings["radar_enable"] == 0, what="set radar_enable 0")
    assert e2e.ctl.armed and e2e.ctl.inject_shot("radar") is False


def test_a_refusal_of_the_controller_stays_at_its_setting(e2e: EndToEnd) -> None:
    """A rule between two settings: the page does not know it, the controller refuses."""
    page = opened(e2e, SectionKey.FLASHES)
    edit(page, "flash_period_us", 401)
    width = e2e.ctl.settings["flash_width_us"]
    edit(page, "flash_count", 5)
    apply(page)
    row = page.controller.rows["flash_period_us"]
    e2e.wait(lambda: "Refused" in row.problem_label.text(), what="the refusal")
    e2e.wait(lambda: not page.controller.sent, what="both answers")
    assert e2e.ctl.settings["flash_count"] == 5 and e2e.ctl.settings["flash_width_us"] == width
    assert [c.title for c in page.changes()] == [cat.controller_text("flash_period_us").title]


def test_the_arm_time_starts_with_the_next_key(e2e: EndToEnd) -> None:
    """``ARM_TIME_TEXT``: Apply itself extends with the old arm time."""
    page = opened(e2e, SectionKey.SESSION)
    e2e.arm_with_r()
    page.arm_time.arm_time.setValue(200)
    assert cat.ARM_TIME_TEXT in page.arm_time.row.note_label.text()
    apply(page)
    e2e.wait(lambda: e2e.arm.arm_time_s == 200, what="the new arm time")
    e2e.settle(0.3)
    assert not [line for line in e2e.arm_lines() if "200" in line] and e2e.ctl.armed
    assert page.changes() == []
    e2e.window.send_with_activity(lambda: cmd.ReadSettings())
    e2e.wait(lambda: e2e.arm_lines()[-1] == "ready extend 200", what="the next activity")
    e2e.key(K.Key_Escape)
    e2e.wait(lambda: e2e.arm.state == "idle" and e2e.arm.can_arm, what="idle")
    e2e.arm_with_r()
    assert e2e.arm_lines()[-1] == "ready 200"


def test_the_tee_watcher_values_and_the_present_arm(e2e: EndToEnd) -> None:
    """Off stops the strobe. The watch flashes and "on" wait for the next arm. The still time
    operates at once in the detector of the app."""
    page = opened(e2e, SectionKey.TEE)
    box = page.tee_box
    config = TeeWatchConfig(zones={"a": TeeZone(640.0, 400.0, 80.0)})
    e2e.proxy.command(cmd.SetTeeWatch(True, config))
    e2e.wait(lambda: e2e.proxy.tee_event is not None and e2e.proxy.tee_event.enabled, what="on")
    e2e.arm_with_r()
    e2e.wait(lambda: page.state.armed, what="armed on the page")
    # The app sets the watch settings before the arm: this is why the page shows them read only.
    before_arm = e2e.sent()[: e2e.sent().index("ready 300")]
    for name in ("watch_hz", "ball_gate"):
        assert any(line.startswith(f"set {name} ") for line in before_arm), name

    watcher = e2e.proxy._app.core.tee
    box.still.setValue(2.5)
    assert tee.STILL_NOW_TEXT in box.still_row.note_label.text()
    apply(page)
    e2e.wait(lambda: watcher._effective_config().still_s == 2.5, what="the detector")
    assert box.status.text().endswith(tee.STILL_NOW_TEXT) and e2e.ctl.armed

    sent = len([line for line in e2e.sent() if line.startswith("set watch_")])
    box.lit.setChecked(False)
    assert cat.APPLIES_TEXTS[Applies.NEXT_ARM] in box.lit_row.note_label.text()
    apply(page)
    e2e.settle(0.4)
    assert e2e.ctl.armed and watcher._effective_config().lit is True
    assert len([line for line in e2e.sent() if line.startswith("set watch_")]) == sent

    box.enabled.setChecked(False)
    assert tee.STOPS_TEXT in box.enabled_row.note_label.text()
    assert "Apply stops the strobe" in page.bar.detail.text() and e2e.ctl.armed
    apply(page)
    e2e.wait(lambda: not e2e.ctl.armed and "stop" in e2e.after("ready 300"), what="the stop")

    # On again while an arm without the tee watcher runs: it waits for the next arm.
    e2e.wait(lambda: e2e.arm.can_arm and e2e.arm.state == "idle", what="idle")
    e2e.arm_with_r()
    e2e.wait(lambda: page.state.armed, what="armed on the page")
    box.enabled.setChecked(True)
    assert cat.APPLIES_TEXTS[Applies.NEXT_ARM] in box.enabled_row.note_label.text()
    apply(page)
    e2e.settle(0.4)
    assert e2e.ctl.armed


def test_a_camera_control_operates_at_once_while_armed(e2e: EndToEnd) -> None:
    page = opened(e2e, SectionKey.CAMERAS)
    e2e.arm_with_r()
    box = page.cameras.boxes["a"]
    e2e.wait(lambda: page.cameras.boxes["a"].connected, what="camera A")
    gain = box.editors["gain"].value() + 1
    box.editors["gain"].setValue(gain)
    assert cat.CAMERA_NOW_TEXT in box.rows["gain"].note_label.text()
    apply(page)
    e2e.wait(lambda: e2e.proxy.camera_settings("a")["gain"] == gain, what="the gain")
    e2e.wait(lambda: not box.sent_values, what="the answer")
    assert e2e.ctl.armed and page.changes() == []


def test_the_switches_of_the_output_and_the_reference_operate_at_once(e2e: EndToEnd) -> None:
    with SimOpenGolfSim() as server:
        e2e.start_from_the_dialog()
        e2e.proxy.command(cmd.SetMode("opengolfsim"))
        page = opened(e2e, SectionKey.OPENGOLFSIM)
        box = page.opengolfsim
        assert box is not None
        e2e.wait(lambda: e2e.proxy.mode == "opengolfsim", what="the mode")
        box.estimated.setChecked(False)
        assert cat.OUTPUT_OFF_TEXT in box.rows["allow_estimated"].note_label.text()
        apply(page)
        box.host.setText(server.host)
        box.port.setText(str(server.port))
        box.connect_button.click()
        e2e.wait(lambda: box.badge.text() == "CONNECTED", what="connected")
        bridge = e2e.proxy._app.core.opengolfsim
        assert bridge.config.allow_estimated is False
        box.estimated.setChecked(True)
        assert cat.OUTPUT_ON_TEXT in box.rows["allow_estimated"].note_label.text()
        apply(page)
        e2e.wait(lambda: bridge.config.allow_estimated is True, what="the new rule")
        assert box.badge.text() == "CONNECTED"  # the connection stays

        page.reference.form.unit_combos["speed"].setCurrentText("km/h")
        assert cat.REFERENCE_TEXT in page.reference.rows["unit_speed"].note_label.text()
        apply(page)
        e2e.wait(
            lambda: e2e.proxy.reference_settings.units["speed"] == "km/h", what="the reference"
        )
        assert page.changes() == []


def test_apply_at_the_end_of_the_session_reaches_the_controller(e2e: EndToEnd) -> None:
    """The question "Apply or discard before you end the session": Apply must not be too late."""
    page = opened(e2e)
    edit(page, "radar_threshold", 7.5)
    e2e.window.end_session_from_menu()
    assert page.asking and e2e.proxy.running
    page.question.apply_button.click()
    e2e.wait(lambda: not e2e.proxy.running, what="the end starts after the answer")
    e2e.proxy.wait_worker(60.0)
    e2e.wait(lambda: e2e.proxy.state == "none", what="the end")
    assert "set radar_threshold 7.5" in e2e.sent()
    assert e2e.ctl.settings["radar_threshold"] == 7.5 and page.changes() == []


def test_r_and_esc_with_the_question_and_the_real_core(e2e: EndToEnd) -> None:
    page = opened(e2e)
    edit(page, "flash_count", 5)
    e2e.key(K.Key_1, Qt.KeyboardModifier.ControlModifier)
    assert page.asking
    e2e.arm_with_r()
    assert page.asking and e2e.arm_lines() == ["ready 300"]
    e2e.key(K.Key_Escape)
    e2e.wait(lambda: not e2e.ctl.armed, what="stop")
    assert not page.asking and len(page.changes()) == 1 and e2e.ctl.settings["flash_count"] == 8


def test_the_limit_of_the_automatic_extension_while_armed(e2e: EndToEnd) -> None:
    page = opened(e2e, SectionKey.SESSION)
    e2e.arm_with_r()
    e2e.wait(lambda: e2e.proxy.arm_state.auto_end_ns is not None, what="the limit")
    before = e2e.proxy.arm_state.auto_end_ns
    edit(page, "auto_limit_s", 1800)
    note = page.controller.rows["auto_limit_s"].note_label.text()
    assert cat.APPLIES_TEXTS[Applies.AUTO_LIMIT] in note
    lines = list(e2e.arm_lines())
    apply(page)
    # The limit that the top bar shows changes at once, by the difference of the two limits. Apply
    # itself is a user activity, thus the time of the last user extension can be later.
    e2e.wait(lambda: e2e.proxy.arm_state.auto_end_ns < before - 1700 * 10**9, what="the new limit")
    e2e.wait(lambda: "auto_limit_s" not in page.controller.sent, what="the answer")
    assert e2e.ctl.armed and set(e2e.arm_lines()) - set(lines) <= {"ready extend 300"}
    # The present arm keeps its time: only an automatic extension uses the limit.
    assert e2e.proxy.arm_state.arm_end_ns - e2e.proxy.now_ns() > 250 * 10**9


def test_a_lost_controller_blocks_the_change_and_the_core_would_not_set_it(
    e2e: EndToEnd, arm_sim_setup: SimSetup
) -> None:
    page = opened(e2e)
    edit(page, "radar_threshold", 7.5)
    arm_sim_setup.server.close()
    e2e.wait(lambda: not page.state.connected, what="the lost link")
    assert cat.NO_LINK_TEXT in page.controller.rows["radar_threshold"].note_label.text()
    assert not page.bar.apply_button.isEnabled() and len(page.changes()) == 1
    e2e.proxy.command(cmd.ChangeSetting("radar_threshold", 7.5))
    e2e.settle(0.5)
    assert e2e.ctl.settings["radar_threshold"] != 7.5


def test_a_camera_that_is_not_connected_gets_its_control_when_it_connects(
    e2e: EndToEnd, arm_sim_setup: SimSetup
) -> None:
    page = opened(e2e, SectionKey.CAMERAS)
    box = page.cameras.boxes["b"]
    e2e.wait(lambda: box.connected, what="camera B")
    layer = arm_sim_setup.layers["b"]
    layer.unplug()
    e2e.wait(lambda: not box.connected, what="the lost camera")
    gain = box.editors["gain"].value() + 3
    box.editors["gain"].setValue(gain)
    assert cat.CAMERA_LATER_TEXT in box.rows["gain"].note_label.text()
    apply(page)
    e2e.settle(0.3)
    layer.plug()
    e2e.wait(lambda: box.connected, what="camera B again")
    e2e.wait(lambda: e2e.proxy.camera_settings("b").get("gain") == gain, what="the gain")
    assert layer.settings()["gain"] == gain


@pytest.mark.parametrize("way", ["Ctrl+1", "end", "close"])
def test_a_refused_change_keeps_the_page_with_the_real_core(e2e: EndToEnd, way: str) -> None:
    page = opened(e2e, SectionKey.FLASHES)
    edit(page, "flash_period_us", 401)
    if way == "Ctrl+1":
        e2e.key(K.Key_1, Qt.KeyboardModifier.ControlModifier)
    elif way == "end":
        e2e.window.end_session_from_menu()
    else:
        e2e.window.close()
    assert page.asking
    page.question.apply_button.click()
    row = page.controller.rows["flash_period_us"]
    e2e.wait(lambda: "Refused" in row.problem_label.text(), what="the refusal")
    e2e.settle(0.3)
    assert e2e.window.page is Page.SETTINGS and e2e.proxy.running and e2e.window.isVisible()
    assert page.question.isVisible() and row.isVisible() and len(page.changes()) == 1
    assert "The app did not" in e2e.window.messages.line.text()


def test_an_applied_change_continues_to_the_page(e2e: EndToEnd) -> None:
    page = opened(e2e)
    edit(page, "radar_threshold", 7.5)
    page.arm_time.arm_time.setValue(200)
    page.cameras.boxes["a"].editors["gain"].setValue(
        page.cameras.boxes["a"].editors["gain"].value() + 1
    )
    e2e.key(K.Key_1, Qt.KeyboardModifier.ControlModifier)
    page.question.apply_button.click()
    e2e.wait(lambda: e2e.window.page is Page.PLAY, what="the page Play")
    assert e2e.ctl.settings["radar_threshold"] == 7.5 and page.changes() == []
    assert e2e.arm.arm_time_s == 200


def test_r_in_a_choice_does_not_arm_the_controller(e2e: EndToEnd) -> None:
    """Safety (review, finding 1): R selected "RCT" and armed the strobe."""
    page = opened(e2e, SectionKey.REFERENCE)
    e2e.wait(lambda: e2e.arm.can_arm, what="can arm")
    combo = page.reference.form.ball_combo
    e2e.window.activateWindow()
    assert QTest.qWaitForWindowActive(e2e.window)
    combo.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(combo, K.Key_R)
    e2e.settle(0.5)
    assert e2e.arm_lines() == [] and not e2e.ctl.armed
    QTest.keyClick(combo, K.Key_Escape)
    e2e.wait(lambda: e2e.sent()[-1] == "stop", what="stop")


def test_the_watch_settings_show_the_values_after_an_arm(e2e: EndToEnd) -> None:
    page = opened(e2e, SectionKey.TEE)
    config = TeeWatchConfig(zones={"a": TeeZone(640.0, 400.0, 80.0)})
    e2e.proxy.command(cmd.SetTeeWatch(True, config))
    e2e.wait(lambda: e2e.proxy.tee_event is not None and e2e.proxy.tee_event.enabled, what="on")
    e2e.window.show_page(Page.PLAY)
    e2e.arm_with_r()
    names = [n for n in page.controller.editors if n.startswith("watch_") or n == "ball_gate"]

    def differs() -> list[str]:
        return [n for n in names if page.controller.editors[n].present != e2e.ctl.settings[n]]

    assert len(names) >= 3 and differs()  # the page has the old values
    lines = list(e2e.arm_lines())
    e2e.window.open_settings(SectionKey.TEE)
    e2e.wait(lambda: not differs(), what="the values of the controller")
    assert e2e.arm_lines() == lines and e2e.ctl.armed  # the read is not a user activity
    print({n: page.controller.editors[n].present for n in names})


def test_what_a_lost_controller_and_a_missing_session_block(
    e2e: EndToEnd, arm_sim_setup: SimSetup
) -> None:
    """The sentence of the design document, 10.2: without the controller only its own settings are
    not possible; without a session also the cameras, the arm time and the reference device."""
    page = opened(e2e)
    box = page.cameras.boxes["a"]
    e2e.wait(lambda: box.connected, what="camera A")
    edit(page, "radar_threshold", 7.5)
    gain = box.editors["gain"].value() + 1
    box.editors["gain"].setValue(gain)
    page.arm_time.arm_time.setValue(200)
    page.reference.form.unit_combos["speed"].setCurrentText("km/h")
    arm_sim_setup.server.close()
    e2e.wait(lambda: not page.state.connected, what="the lost link")
    assert [c.title for c in page.changes() if c.when.blocked] == [
        cat.controller_text("radar_threshold").title
    ]
    apply(page)
    e2e.wait(lambda: e2e.arm.arm_time_s == 200, what="the arm time")
    e2e.wait(lambda: e2e.proxy.camera_settings("a")["gain"] == gain, what="the gain")
    e2e.wait(lambda: e2e.proxy.reference_settings.units["speed"] == "km/h", what="the reference")
    page.discard()
    e2e.window.end_session_from_menu()
    e2e.proxy.wait_worker(60.0)
    e2e.wait(lambda: e2e.proxy.state == "none", what="the end")
    page.arm_time.arm_time.setValue(100)
    page.reference.form.unit_combos["speed"].setCurrentText("m/s")
    changes = page.changes()
    assert len(changes) == 2 and all(c.when.blocked for c in changes)


def test_a_control_that_waits_for_the_camera_can_be_taken_back(
    e2e: EndToEnd, arm_sim_setup: SimSetup
) -> None:
    page = opened(e2e, SectionKey.CAMERAS)
    box = page.cameras.boxes["b"]
    e2e.wait(lambda: box.connected, what="camera B")
    old = box.editors["gain"].value()
    layer = arm_sim_setup.layers["b"]
    layer.unplug()
    e2e.wait(lambda: not box.connected, what="the lost camera")
    note = box.rows["gain"].note_label
    for value in (old + 3, old):
        box.editors["gain"].setValue(value)
        apply(page)
        e2e.wait(lambda v=value: f"Waits for the camera: {v:g}" in note.text(), what="the note")
    layer.plug()
    e2e.wait(lambda: box.connected, what="camera B again")
    e2e.settle(0.3)
    assert layer.settings()["gain"] == old and note.text() == "" and page.changes() == []
