"""The windows after the continue of a session (issue #428) with the mode and the reference data
of issue #140 (design 10.3). The complete path: the start-session window offers the session, the
user continues it, and the real ``CaptureApp`` runs with the simulated controller.

The values are made for the tests. They are not from a device. OpenGolfSim is a simulated server
on a free port.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from integration_rig import SimSetup, crash
from ogs_server import SimOpenGolfSim
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget
from test_ui_end_to_end import EndToEnd
from ui_rig import process_events

from flopshot.core import commands as cmd
from flopshot.core.app import SessionParams
from flopshot.core.referencing import OUTPUT_OFF_TEXT
from flopshot.storage import reference as ref
from flopshot.storage.reference import MEASURED, Device, ReferenceSettings, ReferenceValue
from flopshot.ui.app import AppOptions, start_opengolfsim
from flopshot.ui.preferences import Preferences
from flopshot.ui.session_dialog import SessionDialog

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
SETTINGS = ReferenceSettings(
    device=Device("MLM2PRO", serial="of the file"),
    ball="rpt",
    fields=("ball_speed", "carry"),
    extra={"later": 1},
)


@pytest.fixture
def ogs() -> Iterator[SimOpenGolfSim]:
    with SimOpenGolfSim() as server:
        yield server


Make = Callable[[], EndToEnd]


@pytest.fixture
def make(tmp_path: Path, sim_setup: SimSetup) -> Iterator[Make]:
    """Each call is a new run of the app: a new main window."""
    made: list[EndToEnd] = []

    def build() -> EndToEnd:
        ui = EndToEnd(tmp_path, sim_setup)
        ui.window.offer_open_sessions = True  # as run_app for a real controller
        made.append(ui)
        return ui

    yield build
    for ui in made:
        ui.close()


def ready(ui: EndToEnd) -> None:
    ui.wait(lambda: ui.proxy.running, what="the session runs")
    ui.wait(lambda: len(ui.window.top_bar.cameras) == 2, what="the cameras")
    ui.wait(lambda: ui.arm is not None and ui.arm.state == "idle", what="the stop is confirmed")
    ui.folder = Path(ui.proxy.session.folder)


def trigger(ui: EndToEnd, number: int) -> None:
    ui.ctl.test_ready()
    ui.proxy.command(cmd.ManualTrigger())
    ui.wait(lambda: number in ui.window.records, what=f"record {number}")


def escape(ui: EndToEnd, widget: QWidget) -> None:
    """Esc in ``widget``, then wait until the controller confirms the ``stop`` of that key.

    Esc always sends ``stop``, also from the reference panel. The core sends it later, from its
    own thread. Without this wait it can come after ``test_ready()``: then the simulator is IDLE
    and refuses the trigger (issue #518). The state before the key is "idle" too, so a wait for
    "idle" alone is not sufficient: the state must first be "stopped"."""
    states: list[str] = []

    def note(arm: Any) -> None:
        states.append(arm.state)

    ui.proxy.events.arm_state.connect(note)
    try:
        QTest.keyClick(widget, K.Key_Escape)
        ui.wait(
            lambda: "stopped" in states and states[-1] == "idle",
            what="the stop of Esc is confirmed",
        )
    finally:
        ui.proxy.events.arm_state.disconnect(note)


def first_run(make: Make, mode: str = "capture", typed: str = "") -> Path:
    """One record with the reference value 101 mph, then a crash. ``typed``: a text of the
    panel that is not saved."""
    ui = make()
    params = SessionParams("crashed", ui.tmp_path, mode=mode, reference=SETTINGS)
    assert ui.window.start_with(params, Preferences())
    ready(ui)
    trigger(ui, 1)
    if mode == "capture":
        values = {"ball_speed": ReferenceValue(101.0, "mph", MEASURED)}
        ui.proxy.command(cmd.EnterReference(values, 0, 1))
        count = ui.window.session_box.reference_label
        ui.wait(lambda: count.text() == "reference 1 of 1", what="the count")
    if typed:
        ui.key(K.Key_D)
        edit = ui.window.reference_panel.fields.edits["carry"]
        QTest.keyClicks(edit, typed)
        assert "carry" in ui.window.unsaved_reference_text().lower()
    assert ui.folder is not None
    crash(ui.proxy._app)  # type: ignore[arg-type]
    folder, ui.folder = ui.folder, None
    # The process is gone: its window gives nothing more to the app.
    ui.proxy._state, ui.proxy._app = "none", None
    return folder


def continue_it(ui: EndToEnd) -> None:
    def push() -> None:
        dialog = ui.window.findChild(SessionDialog)
        assert dialog is not None and dialog.offer is not None
        if not dialog.offer.wait_idle():
            dialog.reject()
            return
        dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("opengolfsim"))
        dialog.reference_form.serial_edit.setText("of the window")
        dialog.offer.continue_button.click()

    QTimer.singleShot(50, push)
    ui.window.start_session_dialog()
    ready(ui)
    ui.window.activateWindow()
    ui.window.centralWidget().setFocus()
    process_events()


def settings_of(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "session.json").read_text(encoding="utf-8"))["settings"]


def test_a_capture_session_continues_in_capture_mode(make: Make, ogs: SimOpenGolfSim) -> None:
    """Also with ``--opengolfsim``, and with another mode and other settings in the window."""
    folder = first_run(make, typed="1")
    before = settings_of(folder)
    path = folder / "records" / "0001_shot" / "reference.json"
    data = path.read_bytes()
    ui = make()
    window, panel = ui.window, ui.window.reference_panel
    mine = dataclasses.replace(SETTINGS, device=Device("mine"), extra={})
    window.prefs = Preferences(reference=mine)
    start_opengolfsim(
        window,
        AppOptions(tcp="x", opengolfsim=True, opengolfsim_host=ogs.host, opengolfsim_port=ogs.port),
    )
    continue_it(ui)
    assert ui.proxy.session.folder == folder
    # The mode of the file, the message with the reason, and no output.
    assert ui.proxy.mode == "capture" and window.session_box.mode_label.text() == "Capture mode"
    assert window.mode_actions["capture"].isChecked()
    assert any(OUTPUT_OFF_TEXT in text for text in window.messages.entries())
    assert not window.opengolfsim.wanted
    # The settings of the file. The stored settings of the app do not change.
    assert ui.proxy.reference_settings == window.reference_settings == SETTINGS
    assert window.prefs.reference == mine
    count = window.session_box.reference_label
    ui.wait(lambda: count.text() == "reference 1 of 1", what="the count of the earlier part")
    # The text that was not saved before the crash is lost: the panel starts hidden and empty.
    assert panel.isHidden() and panel.number is None and window.unsaved_reference_text() == ""
    assert path.read_bytes() == data
    # Key D: the last record of the earlier part, with its stored value.
    ui.key(K.Key_D)
    assert panel.active and panel.number == 1
    assert list(panel.fields.edits) == ["ball_speed", "carry"]
    assert panel.fields.edits["ball_speed"].text() == "101"
    assert panel.fields.edits["carry"].text() == ""
    escape(ui, panel.fields.edits["carry"])
    assert not panel.active
    # A new record gets its data.
    trigger(ui, 2)
    ui.wait(lambda: panel.number == 2, what="the panel goes to the new record")
    ui.key(K.Key_D)
    assert panel.active and panel.fields.edits["ball_speed"].text() == ""
    QTest.keyClicks(panel.fields.edits["ball_speed"], "102")
    QTest.keyClick(panel.fields.edits["ball_speed"], K.Key_Return)
    ui.wait(lambda: count.text() == "reference 2 of 2", what="the count with the new record")
    assert path.read_bytes() == data
    new = ref.read_reference(folder / "records" / "0002_shot").reference
    assert new.state.values["ball_speed"].value == 102.0
    ui.close()
    assert settings_of(folder) == before and ogs.connections == 0


@pytest.mark.parametrize("option", [True, False])
def test_an_opengolfsim_session_continues_in_opengolfsim_mode(
    make: Make, ogs: SimOpenGolfSim, option: bool
) -> None:
    """The rules of a new session in that mode: the output is on only after an action of the
    user in this run (the option ``--opengolfsim`` or Connect)."""
    folder = first_run(make, "opengolfsim")
    ui = make()
    control = ui.window.opengolfsim
    if option:
        run = AppOptions(
            tcp="x", opengolfsim=True, opengolfsim_host=ogs.host, opengolfsim_port=ogs.port
        )
        start_opengolfsim(ui.window, run)
    continue_it(ui)
    assert ui.proxy.mode == "opengolfsim"
    assert ui.window.session_box.mode_label.text() == "OpenGolfSim mode"
    assert not any(OUTPUT_OFF_TEXT in text for text in ui.window.messages.entries())
    if not option:
        ui.settle(0.3)
        assert not control.wanted and ogs.connections == 0
        assert control.turn_on(
            dataclasses.replace(control.settings, host=ogs.host, port=ogs.port)
        )  # Connect
    ui.wait(lambda: control.connected, what="the output is connected")
    ui.close()
    assert settings_of(folder)["mode"] == "opengolfsim"
