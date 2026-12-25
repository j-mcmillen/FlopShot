"""The edit of the reference data in the shot browser (issue #140; design section 10.2). Qt runs
offscreen. The values are made for the tests. They are not from a device."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from browser_rig import FakeEvents, FakeProxy, FakeSession
from core_rig import Rig
from dataset_rig import add_missed, add_shot, make_session
from PySide6.QtCore import Qt, Signal
from PySide6.QtTest import QTest
from ui_rig import process_events, qapp

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.dataset import reference_edit as edit
from flopshot.dataset.reference_edit import ReferenceEditor
from flopshot.storage import reference as ref
from flopshot.storage.lock import SessionLock
from flopshot.storage.reference import MEASURED, Device, ReferenceSettings, ReferenceValue
from flopshot.ui.browser_api import ENDED_TEXT, load_api
from flopshot.ui.browser_reference import NOTHING_TYPED_TEXT
from flopshot.ui.browser_window import CLOSE_REFERENCE_TEXT, BrowserWindow

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

UTC = "2026-12-27T15:04:05.000000Z"
KEY = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier


def set_settings(session: Path, settings: ReferenceSettings) -> None:
    path = session / "session.json"
    data = json.loads(path.read_text("utf-8"))
    data["settings"] = {"reference": ref.reference_settings_to_json(settings)}
    path.write_text(json.dumps(data), encoding="utf-8")


def stored(folder: Path) -> ref.Reference:
    return ref.read_reference(folder).reference


class Events(FakeEvents):
    reference_changed = Signal(object)


class BrowserCase:
    def __init__(self, root: Path, proxy: FakeProxy) -> None:
        qapp()
        self.proxy = proxy
        self.window = BrowserWindow(None, proxy, root, load_api())
        self.window.show()
        self.wait()
        self.panel = self.window.reference_panel

    def wait(self) -> None:
        for _ in range(3):
            assert self.window.runner.wait_idle(20.0)
            process_events()

    def select(self, *numbers: int) -> None:
        records = self.window.model.records
        self.window.select_rows([i for i, r in enumerate(records) if r.number in numbers])
        self.window.side_tabs.setCurrentWidget(self.panel)
        self.wait()

    def type_text(self, key: str, text: str) -> None:
        field = self.panel.fields.edits[key]
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, text)

    def press(self, key: str, k: Qt.Key, modifiers: Any = Qt.KeyboardModifier.NoModifier) -> None:
        QTest.keyClick(self.panel.fields.edits[key], k, modifiers)
        self.wait()

    def close(self) -> None:
        self.window.close()
        process_events()


@pytest.fixture
def session(tmp_path: Path) -> Path:
    folder = make_session(tmp_path)
    add_shot(folder, 1)
    add_missed(folder, 2)
    set_settings(
        folder,
        ReferenceSettings(
            device=Device("Rapsodo MLM2PRO", "SN1"),
            ball="rpt",
            units={"speed": "km/h", "distance": "yd", "apex": "yd"},
            fields=("spin_rate", "ball_speed"),
        ),
    )
    return folder


@pytest.fixture
def case(session: Path) -> Iterator[BrowserCase]:
    case = BrowserCase(session.parent, FakeProxy())
    yield case
    case.close()


# ---------------------------------------------------------------- a session that does not run


def test_the_values_of_a_session_that_is_not_running(case: BrowserCase, session: Path) -> None:
    panel, folder = case.panel, session / "records" / "0001_shot"
    case.select(1)
    assert list(panel.fields.edits) == ["spin_rate", "ball_speed"]
    assert panel.fields.titles["ball_speed"].text() == "Ball km/h"
    assert panel.reading.text() == "no reference data"
    assert not panel.clear_button.isEnabled() and not panel.undo_button.isEnabled()
    case.type_text("ball_speed", "200,5")
    case.press("ball_speed", KEY.Key_Return)
    state = stored(folder).state
    assert state.values == {"ball_speed": ReferenceValue(200.5, "km/h", MEASURED)}
    assert state.source == "manual" and state.ball == "rpt" and state.device.serial == "SN1"
    assert [h.source for h in stored(folder).history] == ["browser"]
    assert panel.message.text().startswith("#0001: saved.")
    assert panel.reading.text() == "ball speed 200.5 km/h"
    # The labels and the other files did not change, and no command went to the core.
    assert not case.proxy.commands
    # Undo and redo with the key, no reading, clear.
    case.press("ball_speed", KEY.Key_Z, CTRL)
    assert stored(folder).state.reading == ref.NONE
    assert panel.fields.edits["ball_speed"].text() == ""
    case.press("ball_speed", KEY.Key_Z, CTRL)
    assert stored(folder).state.values["ball_speed"].value == 200.5
    case.press("ball_speed", KEY.Key_D, CTRL)
    assert stored(folder).state.reading == ref.NO_READING and panel.reading.text() == "no reading"
    panel.clear_button.click()
    case.wait()
    assert stored(folder).state.reading == ref.NONE and len(stored(folder).history) == 5


def test_a_missed_shot_record_and_a_bad_text(case: BrowserCase, session: Path) -> None:
    folder, panel = session / "records" / "0002_missed", case.panel
    case.select(2)
    case.type_text("spin_rate", "7,100")
    panel.save_button.click()
    case.wait()
    assert "without the comma" in panel.message.text()
    assert not (folder / "reference.json").exists()
    case.type_text("spin_rate", "7100")
    panel.save_button.click()
    case.wait()
    assert stored(folder).state.values["spin_rate"].value == 7100.0
    case.type_text("spin_rate", "x")
    panel.fields.edits["spin_rate"].clear()
    panel.save_button.click()
    assert panel.message.text() == NOTHING_TYPED_TEXT


def test_a_record_keeps_its_device_and_its_ball(case: BrowserCase, session: Path) -> None:
    """The settings of the session changed after the entry: an edit of one value does not change
    the device and the ball type of the record."""
    folder = session / "records" / "0001_shot"
    values = {
        "ball_speed": ReferenceValue(100.0, "mph", MEASURED),
        "carry": ReferenceValue(140.0, "yd", "calculated"),
    }
    command = ref.set_values(
        ref.EMPTY, values, utc=UTC, source="manual", device=Device("Other"), ball="soft"
    )
    ref.write_command(folder, command)
    case.select(1)
    assert case.panel.fields.titles["ball_speed"].text() == "Ball mph"  # the unit of the value
    case.type_text("ball_speed", "101")
    case.type_text("spin_rate", "5000")
    case.press("spin_rate", KEY.Key_Return)
    state = stored(folder).state
    assert state.device.model == "Other" and state.ball == "soft"
    assert state.values["ball_speed"] == ReferenceValue(101.0, "mph", MEASURED)
    assert state.values["spin_rate"].kind == "calculated"  # not an RPT ball
    assert state.values["carry"] == values["carry"]  # the editor does not show this field


def test_a_different_program_changed_the_file(case: BrowserCase, session: Path) -> None:
    folder, panel = session / "records" / "0001_shot", case.panel
    case.select(1)
    case.type_text("ball_speed", "200")
    command = ref.set_no_reading(ref.EMPTY, utc=UTC, source="manual", device=Device(), ball=None)
    ref.write_command(folder, command)
    case.press("ball_speed", KEY.Key_Return)
    assert panel.message.text() == edit.CONFLICT_TEXT.format(number=1)
    assert stored(folder).state.reading == ref.NO_READING
    assert panel.reading.text() == "no reading"  # the browser read the file again
    assert panel.fields.edits["ball_speed"].text() == ""  # and shows the new data
    # A damaged file is not replaced.
    (folder / "reference.json").write_text("{", "utf-8")
    case.window.read_again()
    case.wait()
    assert "cannot be read" in panel.message.text() and not panel.save_button.isEnabled()


def test_a_session_that_another_app_has_open(case: BrowserCase, session: Path) -> None:
    case.select(1)
    lock = SessionLock.acquire(session)
    try:
        case.type_text("ball_speed", "200")
        case.press("ball_speed", KEY.Key_Return)
        assert "The reference data was not changed" in case.panel.message.text()
    finally:
        lock.release()
    assert not (session / "records" / "0001_shot" / "reference.json").exists()


def typed(case: BrowserCase) -> dict[str, str]:
    case.type_text("spin_rate", "7000")
    case.type_text("ball_speed", "200")
    case.press("ball_speed", KEY.Key_Return)
    return case.panel.fields.texts()


TYPED = {"spin_rate": "7000", "ball_speed": "200"}


def test_a_refused_write_keeps_the_typed_values(case: BrowserCase, session: Path) -> None:
    """Review R3: another app has the session open. The user pushes Save again later."""
    case.select(1)
    lock = SessionLock.acquire(session)
    try:
        assert typed(case) == TYPED
        assert "The reference data was not changed" in case.panel.message.text()
    finally:
        lock.release()
    case.panel.save_button.click()
    case.wait()
    state = stored(session / "records" / "0001_shot").state
    assert {k: v.value for k, v in state.values.items()} == {"spin_rate": 7000, "ball_speed": 200}


def test_a_failed_write_keeps_the_typed_values(
    case: BrowserCase, session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_args: Any) -> None:
        raise OSError("full")

    case.select(1)
    with monkeypatch.context() as patch:
        patch.setattr(ref, "write_json_atomic", full)
        assert typed(case) == TYPED
        assert "full" in case.panel.message.text()
    case.press("ball_speed", KEY.Key_Return)
    assert stored(session / "records" / "0001_shot").state.values["spin_rate"].value == 7000


def test_only_one_record_can_change(case: BrowserCase) -> None:
    case.select(1, 2)
    assert case.panel.title.text() == "Select one record"
    assert not any(b.isEnabled() for b in case.panel.buttons())
    assert not case.panel.fields.isEnabled()


def test_the_window_does_not_close_while_a_change_waits(case: BrowserCase) -> None:
    case.panel.pending = 1
    assert case.window.close_refusal() == CLOSE_REFERENCE_TEXT
    case.panel.pending = 0
    assert case.window.close_refusal() is None


# ---------------------------------------------------------------- Esc is Stop (safety)


@pytest.mark.parametrize("text", ["", "125"])
def test_esc_in_a_field_of_the_editor_sends_only_stop(case: BrowserCase, text: str) -> None:
    case.select(1)
    case.type_text("ball_speed", text)
    for modifiers in (Qt.KeyboardModifier.NoModifier, CTRL, Qt.KeyboardModifier.ShiftModifier):
        case.proxy.commands.clear()
        case.press("ball_speed", KEY.Key_Escape, modifiers)
        assert case.proxy.commands == [cmd.Stop()]
    assert case.window.isVisible()
    assert case.panel.data is not None and case.panel.data.reference == ref.EMPTY  # not saved


# ---------------------------------------------------------------- the running session


class CoreProxy(FakeProxy):
    """A proxy over a real core with a manual writer: the command is done at once."""

    def __init__(self, rig: Rig) -> None:
        super().__init__(Events(), state="running", session=FakeSession(rig.session.folder))
        self.rig = rig
        self.closed = False
        rig.core.add_listener(self.on_event)

    def on_event(self, event: object) -> None:
        if isinstance(event, out.ReferenceChanged):
            self.events.reference_changed.emit(event)  # type: ignore[attr-defined]

    def command(self, command: Any) -> bool:
        self.commands.append(command)
        if self.closed:
            return False
        self.rig.core.handle(command)
        self.rig.written()
        return True


@pytest.fixture
def running(tmp_path: Path) -> Iterator[BrowserCase]:
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", 5.035)
    rig.frame("b", 5.035)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.written()
    case = BrowserCase(tmp_path, CoreProxy(rig))
    yield case
    case.close()
    rig.session.close()


def test_a_record_of_the_running_session_goes_through_the_core(running: BrowserCase) -> None:
    proxy: Any = running.proxy
    folder = proxy.rig.session.records_dir / "0001_shot"
    running.select(1)
    running.type_text("ball_speed", "125")
    running.press("ball_speed", KEY.Key_Return)
    assert proxy.names() == ["EditRecordReference"]
    assert stored(folder).state.values["ball_speed"].value == 125.0
    assert running.panel.message.text().startswith("#0001: saved.")
    # The reference panel of the main window changes the record: the editor shows it.
    proxy.command(cmd.EnterReference(None))
    running.wait()
    assert running.panel.reading.text() == "no reading"
    running.panel.undo_button.click()
    running.wait()
    assert stored(folder).state.values["ball_speed"].value == 125.0
    assert [h.source for h in stored(folder).history] == ["browser", "manual", "browser"]


def test_a_change_after_the_session_end_is_told(running: BrowserCase) -> None:
    proxy: Any = running.proxy
    running.select(1)
    proxy.closed = True  # as AppProxy without a session
    running.type_text("ball_speed", "125")
    running.press("ball_speed", KEY.Key_Return)
    assert ENDED_TEXT in running.panel.message.text()
    assert running.panel.fields.edits["ball_speed"].text() == "125"  # nothing is lost
    assert not (proxy.rig.session.records_dir / "0001_shot" / "reference.json").exists()


def test_a_change_that_waits_for_the_writer() -> None:
    from concurrent.futures import Future

    class Running:
        folder = Path("s")

        def submit_reference_command(self, *_args: Any) -> Future[Any]:
            return Future()  # for example a pending rename of the record

    editor = ReferenceEditor(Running())  # type: ignore[arg-type]
    editor.timeout_s = 0.01
    command = ref.set_no_reading(ref.EMPTY, utc=UTC, source="manual", device=Device(), ball=None)
    result = editor.submit(Path("s"), 1, "shot", Path("s") / "records" / "0001_shot", command)
    assert result.ok and len(result.submitted) == 1 and not result.written
