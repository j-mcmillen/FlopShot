"""The windows with the real CaptureApp, the simulated controller and the test cameras.

These are the only UI tests that arm: they use ``arm_sim_setup`` (arm commands permitted). Each
test checks the lines that the app sent in ``link.log`` (shot-record-format 6.3), and the
windows. The keys go to the main window as the user pushes them (QTest), so that the path of
design 11 (key, UserActivity, command, arm manager) is the path under test.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from integration_rig import running_session_info
from PySide6.QtCore import QPoint, QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox
from test_core_safety import is_arm_command
from ui_rig import process_events, qapp

from flopshot.core.app import CaptureApp
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import SimSetup
from flopshot.ui import bench_arm
from flopshot.ui.bridge import AppProxy
from flopshot.ui.keys import Action
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences
from flopshot.ui.session_dialog import SessionDialog
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.shot_entry import MISSED_TEXT

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
#: The waits of ``start_from_the_dialog`` (s): long for a loaded machine. A failed start
#: does not wait (see there).
DIALOG_WAIT_S = 30.0
ACTIVE_WAIT_S = 30.0
START_WAIT_S = 60.0
#: The usual limit of ``EndToEnd.wait``: only a condition that never comes needs it all.
WAIT_S = 60.0


def sent_lines(folder: Path) -> list[str]:
    """The lines that the app sent (link.log ``>``), without the request numbers. The writer
    thread of link.log can be in the middle of a line: a last line without its end is left
    out."""
    path = folder / "link.log"
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    rows = text.split("\n")[:-1]  # the part after the last line end is not complete
    out: list[str] = []
    for row in rows:
        parts = row.split("\t")
        if len(parts) == 3 and parts[1] == ">":
            line = parts[2]
            out.append(line.split(" ", 1)[1] if line.startswith("@") else line)
    return out


class EndToEnd:
    """The main window over an ``AppProxy`` whose factory makes the real ``CaptureApp``."""

    def __init__(self, tmp_path: Path, sim: SimSetup, **core_args: Any) -> None:
        """``core_args``: more arguments of ``CaptureApp``."""
        self.qt = qapp()
        self.sim = sim
        self.ctl = sim.server.controller
        self.tmp_path = tmp_path
        self.live_analysis = False  # a test sets it before the session start

        def factory(params: Any, listeners: Any) -> CaptureApp:
            transport = TcpTransport("127.0.0.1", sim.server.port)
            return CaptureApp(
                params,
                transport,
                sim.cameras,
                listeners=listeners,
                link_options={"reconnect_s": 0.2},
                live_analysis=self.live_analysis,
                **core_args,
            )

        self.proxy = AppProxy(factory, autostart_timer=False)
        self.store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
        self.window = MainWindow(self.proxy, Preferences(), store=self.store, data_root=tmp_path)
        self.window.confirm = lambda text: True  # type: ignore[method-assign]
        self.window.show()
        self.window.activateWindow()
        self.window.centralWidget().setFocus()
        self.folder: Path | None = None
        process_events()

    # ------------------------------------------------------------------ helpers

    def wait(
        self,
        condition: Callable[[], bool],
        timeout: float = WAIT_S,
        what: str = "",
        failed: Callable[[], bool] | None = None,
    ) -> None:
        """Wait until ``condition``; fail after ``timeout``, or at once when ``failed``. The
        failure text gives the state of the proxy and the last messages of the window."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.proxy.drain()
            process_events()
            if condition():
                return
            if failed is not None and failed():
                break
            time.sleep(0.02)
        pytest.fail(f"the condition did not become true: {what} ({self.situation()})")

    def situation(self) -> str:
        """The proxy state, the last messages of the window and the tee state (for a failure
        text)."""
        messages = self.window.messages.entries()[:4]  # the newest first
        event = self.proxy.tee_event
        tee = None if event is None else (event.enabled, event.reason, event.gate, event.status)
        return f"proxy state {self.proxy.state!r}, last messages {messages}, tee {tee}"

    def settle(self, seconds: float) -> None:
        """Run the event loop for a time (to show that something does NOT occur)."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.proxy.drain()
            process_events()
            time.sleep(0.02)

    def sent(self) -> list[str]:
        assert self.folder is not None
        return sent_lines(self.folder)

    def after(self, line: str) -> list[str]:
        """The lines sent after the first ``line`` (empty if it is not there yet)."""
        lines = self.sent()
        return lines[lines.index(line) + 1 :] if line in lines else []

    def arm_lines(self) -> list[str]:
        return [line for line in self.sent() if is_arm_command(line)]

    def key(
        self, key: Qt.Key, modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier
    ) -> None:
        QTest.keyClick(self.window.centralWidget(), key, modifiers)
        process_events()

    def arm_text(self) -> str:
        return self.window.top_bar.arm_label.text()

    @property
    def arm(self) -> Any:
        return self.proxy.arm_state

    def start_from_the_dialog(self, name: str = "e2e") -> None:
        """Session, Start a session...: the dialog is filled by code and accepted.

        Under load (the full suite, other processes) the dialog, the activation of the main
        window and the session start can each take seconds: the waits are long, but a start
        that failed ends the wait at once, and each failure text tells which step and why
        (the flaky failure "session running" of the final check gave no cause)."""

        deadline = time.monotonic() + DIALOG_WAIT_S
        accepted: list[bool] = []

        def fill() -> None:
            dialogs = [d for d in self.window.findChildren(SessionDialog) if d.isVisible()]
            if len(dialogs) != 1:
                if time.monotonic() < deadline:
                    QTimer.singleShot(50, fill)  # not open yet: try again
                else:
                    for d in dialogs:
                        d.reject()  # never leave the test in the dialog's event loop
                return
            (dialog,) = dialogs
            dialog.name_edit.setText(name)
            dialog.players_edit.setText("Jordan, Pete")
            dialog.player_combo.setCurrentText("Jordan")
            dialog.club_combo.setCurrentText("7i")
            dialog.location_edit.setText("garage")
            box = dialog.findChild(QDialogButtonBox)
            assert box is not None
            box.button(QDialogButtonBox.StandardButton.Ok).click()
            accepted.append(True)

        QTimer.singleShot(50, fill)
        self.window.start_action.trigger()
        assert accepted, f"the session dialog was not filled in ({self.situation()})"
        # The keys go to the active window: wait until the main window is active again
        # (under load the platform can keep the closed dialog active for a short time).
        self.window.activateWindow()
        self.wait(
            lambda: QApplication.activeWindow() is self.window, ACTIVE_WAIT_S, "active window"
        )
        # A start that failed (AppStarted not ok) puts the proxy back to "none": fail at once
        # with the message of the window, not after the time-out.
        self.wait(
            lambda: self.proxy.running,
            START_WAIT_S,
            "session running",
            failed=lambda: self.proxy.state == "none",
        )
        self.folder = Path(self.proxy.session.folder)
        assert self.proxy.params.name == name and self.proxy.params.player == "Jordan"
        self.wait(
            lambda: self.arm is not None and self.arm.can_arm and self.arm.state == "idle",
            what="the app can arm",
        )
        self.wait(
            lambda: all(
                s is not None and s.connected for s in self.window.top_bar.cameras.values()
            ),
            what="cameras",
        )

    def push_ready(self) -> None:
        n = len(self.arm_lines())
        self.key(K.Key_R)
        self.wait(lambda: len(self.arm_lines()) > n, what="an arm line")

    def arm_with_r(self) -> None:
        self.push_ready()
        self.wait(lambda: self.ctl.armed and self.arm.state == "armed", what="armed")

    def shot(self, n: int) -> None:
        """A shot of the simulator (radar trigger) with synthetic balls: the n-th record. The
        simulator takes a trigger only in READY (not in the lock-out after the last shot)."""
        self.wait(lambda: self.ctl.inject_shot("radar"), 5.0, "the simulator took the trigger")
        self.wait(
            lambda: len([s for s in self.window.history.summaries if s.kind == "shot"]) >= n,
            what=f"shot record {n}",
        )

    def close(self) -> None:
        if self.proxy.state in ("starting", "running"):
            self.proxy.wait_worker(30.0)
            self.proxy.drain()
            self.window.end_session()
        self.proxy.wait_worker(60.0)
        self.proxy.drain()
        self.window.tee_page.discard()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self.window)
        self.window.close_after_end = False
        self.window.close()
        self.window.deleteLater()
        process_events()


@pytest.fixture
def e2e(tmp_path: Path, arm_sim_setup: SimSetup) -> Iterator[EndToEnd]:
    rig = EndToEnd(tmp_path, arm_sim_setup)
    try:
        yield rig
    finally:
        rig.close()
    if rig.folder is not None:
        assert rig.sent()[-1] == "stop"  # the session end sends stop last (design 9)
    assert not arm_sim_setup.server.controller.armed


def test_arm_shots_extensions_and_esc(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog()
    assert e2e.arm_lines() == []  # no arm at the session start
    assert e2e.arm_text() == "NOT ARMED"
    e2e.arm_with_r()
    assert e2e.arm_lines() == ["ready 300"]
    assert e2e.ctl.mode == "normal"
    e2e.wait(lambda: e2e.arm_text().startswith("ARMED "), what="ARMED in the status row")
    left = int(e2e.arm_text().split()[1])
    assert 290 <= left <= 300  # the countdown of the arm time
    e2e.shot(1)
    e2e.wait(lambda: e2e.arm_lines()[-1] == "ready auto 300", what="ready auto")
    e2e.shot(2)
    e2e.wait(lambda: e2e.arm_lines().count("ready auto 300") == 2, what="second ready auto")
    shots = [s for s in e2e.window.history.summaries if s.kind == "shot"]
    assert len(shots) == 2 and e2e.window.capture_checks.verdict_text == "PASS"
    assert e2e.window.image_pair.views["a"].has_image

    before = len(e2e.arm_lines())
    e2e.key(K.Key_C)  # a key other than R: the extend-only command (issue #50)
    e2e.wait(lambda: len(e2e.arm_lines()) > before, what="extension by a key")
    e2e.settle(0.5)
    assert e2e.arm_lines()[before:] == ["ready extend 300"], "one extension, no plain 'ready'"
    assert e2e.ctl.armed and e2e.ctl.mode == "normal"
    before = len(e2e.arm_lines())
    e2e.key(K.Key_R)  # R while armed: UserActivity, then Ready
    e2e.wait(lambda: "ready 300" in e2e.arm_lines()[before:], what="R extension")
    e2e.settle(0.3)
    # The extend-only command of the UserActivity goes first, or Ready drops it in the queue.
    after_r = e2e.arm_lines()[before:]
    assert after_r in (["ready 300"], ["ready extend 300", "ready 300"])

    e2e.key(K.Key_Escape)
    e2e.wait(lambda: e2e.sent()[-1] == "stop", 1.0, "stop at once")
    e2e.wait(lambda: not e2e.ctl.armed and e2e.arm.state == "idle", what="idle")
    assert e2e.arm_text() == "NOT ARMED"
    lines = e2e.sent()
    after_stop = lines[len(lines) - 1 - lines[::-1].index("stop") :]
    assert [line for line in after_stop if is_arm_command(line)] == []


def test_fault_window_stop_once_acknowledge_and_arm_again(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog()
    e2e.arm_with_r()
    before = len(e2e.sent())
    e2e.ctl.inject_fault()
    e2e.wait(
        lambda: e2e.window.fault_window is not None and e2e.window.fault_window.isVisible(),
        what="fault window",
    )
    fault = e2e.window.fault_window
    assert fault is not None and fault.power_label.isVisible()  # the default text: power off
    e2e.wait(lambda: "stop" in e2e.sent()[before:], what="stop after the fault")
    e2e.settle(0.5)
    assert e2e.sent()[before:].count("stop") == 1
    assert e2e.arm.state == "fault" and e2e.arm_text().startswith("FAULT")
    arms = len(e2e.arm_lines())
    e2e.key(K.Key_R)
    e2e.settle(0.5)
    assert len(e2e.arm_lines()) == arms and not e2e.ctl.armed
    assert "fault window" in e2e.window.messages.line.text()
    fault.close_button.click()
    e2e.wait(lambda: e2e.arm.state == "idle" and e2e.arm.can_arm, what="fault cleared")
    assert e2e.window.fault_window is None
    e2e.arm_with_r()
    assert e2e.arm_lines()[-1] == "ready 300"


def test_the_pictures_with_a_lamp_stop_refuse_r_and_restore_the_mode(e2e: EndToEnd) -> None:
    """The old setup preview window without the light (design 10.1): the button, not the page."""
    e2e.start_from_the_dialog()
    e2e.arm_with_r()
    before = len(e2e.sent())
    e2e.window.tee_zones_action.trigger()
    page = e2e.window.tee_page
    e2e.settle(0.5)
    assert len(e2e.sent()) == before and e2e.ctl.armed  # to show the page sends nothing
    assert page.look_button.isVisible() and "Stop the strobe" in page.look_button.text()
    page.look_button.click()
    e2e.wait(lambda: "stop" in e2e.sent()[before:], what="stop for the pictures")
    e2e.wait(lambda: not e2e.ctl.armed, what="disarmed")

    def modes(mode: str) -> bool:
        return all(s is not None and s.mode == mode for s in e2e.window.top_bar.cameras.values())

    e2e.wait(lambda: modes("stream"), what="stream mode")
    e2e.wait(lambda: page.feeds["a"].image is not None, what="a picture")
    arms = len(e2e.arm_lines())
    e2e.key(K.Key_R)
    e2e.settle(0.5)
    assert len(e2e.arm_lines()) == arms and not e2e.ctl.armed and not e2e.arm.can_arm
    assert "End the pictures, or leave Tee zones." in e2e.window.top_bar.banner.state.text
    assert "The page Tee zones is open." in e2e.window.messages.line.text()
    page.end_button.click()
    e2e.wait(lambda: modes("trigger"), what="trigger mode again")
    e2e.wait(lambda: e2e.arm.can_arm, what="can arm again")
    e2e.arm_with_r()


def test_the_page_settings_reads_and_changes_the_sim_settings(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog()
    e2e.window.settings_action.trigger()
    page = e2e.window.settings_page
    tab = page.controller
    e2e.wait(lambda: "flash_count" in tab.editors, what="the editors")
    assert e2e.sent().count("get") >= 1
    sim = e2e.ctl.settings
    for name, editor in tab.editors.items():
        assert editor.value() == sim[name], name
    assert "Range 1 to 16" in tab.rows["flash_count"].info_label.text()
    assert "camera_sync" in tab.rows["camera_sync"].info_label.text()

    editor = tab.editors["flash_count"]
    editor.widget.setValue(4)  # type: ignore[attr-defined]
    page.bar.apply_button.click()
    e2e.wait(lambda: sim["flash_count"] == 4, what="set flash_count 4")
    e2e.wait(lambda: editor.baseline == 4 and not editor.changed(), what="new values")
    e2e.wait(lambda: e2e.after("set flash_count 4").count("get") >= 1, what="get after set")
    lines = e2e.sent()
    index = lines.index("set flash_count 4")
    assert "get" in lines[index + 1 :]
    assert [line for line in lines if line.startswith("set ")] == ["set flash_count 4"]

    editor.widget.setMaximum(99)  # type: ignore[attr-defined]
    editor.widget.setValue(99)  # type: ignore[attr-defined]  # outside the range: refused
    page.bar.apply_button.click()
    refusal = "Refused: The value must be a whole number in the range that 'get' shows."
    problem = tab.rows["flash_count"].problem_label
    e2e.wait(lambda: refusal in problem.text(), what="the refusal at the setting")
    e2e.wait(lambda: "set flash_count 99" in e2e.sent(), what="set flash_count 99")
    assert sim["flash_count"] == 4 and editor.value() == 99 and editor.changed()
    assert len(page.changes()) == 1  # it stays, until the user discards it
    page.bar.discard_button.click()
    assert editor.value() == 4 and page.changes() == [] and problem.text() == ""
    assert e2e.arm_lines() == []


def test_bench_arm_from_the_page_settings(e2e: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> None:
    e2e.start_from_the_dialog()
    e2e.window.settings_action.trigger()
    e2e.window.settings_page.show_section(SectionKey.BENCH)
    strobe = e2e.window.settings_page.bench
    assert strobe.bench_button.isEnabled()  # IDLE and can arm, from the last ArmState
    questions: list[str] = []
    answer = [False]

    def fake_run(box: QMessageBox) -> bool:
        questions.append(box.text())
        return answer[0]

    monkeypatch.setattr(bench_arm, "run_confirm_box", fake_run)
    strobe.seconds.setValue(20)
    strobe.bench_button.click()
    e2e.settle(0.5)
    assert len(questions) == 1 and e2e.arm_lines() == [] and not e2e.ctl.armed

    answer[0] = True
    strobe.bench_button.click()
    e2e.wait(lambda: e2e.arm_lines() == ["ready bench 20"], what="ready bench 20 in link.log")
    e2e.wait(lambda: e2e.ctl.armed, what="bench arm")
    assert e2e.ctl.mode == "bench"
    e2e.wait(lambda: e2e.arm.state == "bench", what="bench state")
    assert not strobe.bench_button.isEnabled()
    assert "BENCH" in strobe.state_label.text()
    assert e2e.arm_text().startswith("ARMED (bench test)")
    e2e.key(K.Key_C)  # a bench arm has no extension
    e2e.settle(0.3)
    assert e2e.arm_lines() == ["ready bench 20"]
    e2e.window.buttons[Action.STOP].click()
    e2e.wait(lambda: not e2e.ctl.armed and e2e.sent()[-1] == "stop", what="stop")


def test_the_reference_data_goes_from_the_keys_to_the_record(e2e: EndToEnd) -> None:
    """Issue #140 with the real core and the real storage writer: key D, the values, Enter, and
    Esc in a field stops an armed strobe. The values are made for the test."""
    e2e.start_from_the_dialog()
    assert e2e.window.session_box.mode_label.text() == "Capture mode"
    e2e.arm_with_r()
    e2e.shot(1)
    e2e.wait(lambda: e2e.arm_lines()[-1] == "ready auto 300", what="ready auto")
    lines = len(e2e.arm_lines())
    panel = e2e.window.reference_panel
    e2e.key(K.Key_D)
    assert panel.active and panel.number == 1
    QTest.keyClicks(panel.fields.edits["ball_speed"], "125.3")
    QTest.keyClick(panel.fields.edits["ball_speed"], K.Key_Return)
    count = e2e.window.session_box.reference_label
    e2e.wait(lambda: count.text() == "reference 1 of 1", what="the count of the reference data")
    assert e2e.folder is not None
    path = e2e.folder / "records" / "0001_shot" / "reference.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["values"]["ball_speed"] == {"value": 125.3, "unit": "mph", "kind": "measured"}
    settings = running_session_info(e2e.proxy._app).extra["settings"]
    assert settings["mode"] == "capture" and settings["reference"]["auto_open"] is False
    # Key D and Enter are user activity, as each key (issue #50): they only extend the arm.
    assert set(e2e.arm_lines()[lines:]) <= {"ready extend 300"}
    e2e.key(K.Key_D)
    QTest.keyClicks(panel.fields.edits["club_speed"], "9")
    assert e2e.ctl.armed
    QTest.keyClick(panel.fields.edits["club_speed"], K.Key_Escape)
    e2e.wait(lambda: e2e.sent()[-1] == "stop", 1.0, "stop at once")
    e2e.wait(lambda: not e2e.ctl.armed and e2e.arm.state == "idle", what="idle")
    assert "club_speed" not in json.loads(path.read_text(encoding="utf-8"))["values"]


def test_missed_shot_key_dumps_and_adds_a_missed_record(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog()
    progress: list[Any] = []
    e2e.proxy.events.dump_progress.connect(progress.append)
    e2e.key(K.Key_M)
    e2e.wait(lambda: any(s.kind == "missed" for s in e2e.window.history.summaries), 30.0, "missed")
    assert progress, "no DumpProgress before the record"
    (missed,) = [s for s in e2e.window.history.summaries if s.kind == "missed"]
    assert e2e.window.history.row_texts()[0][0] == f"#{missed.number:04d}"
    assert e2e.window.history.results()[0] == missed.verdict_text
    assert e2e.window.capture_checks.verdict_text == "MISSED"
    assert e2e.window.shot_header.dump_number is None
    e2e.wait(lambda: any(line.startswith("dump") for line in e2e.sent()), what="dump")
    assert e2e.arm_lines() == []


def test_a_shot_during_a_missed_shot_transfer(e2e: EndToEnd) -> None:
    """Issue #576: while the data of the missed shot 2 and of shot 3 come, key F changes the record
    that the header names (controller-link.md 7.6, core/labelling.py)."""
    e2e.start_from_the_dialog()
    w, header = e2e.window, e2e.window.shot_header
    e2e.arm_with_r()
    e2e.shot(1)
    e2e.wait(lambda: e2e.arm.state == "armed", what="the next arm")
    faults = e2e.sim.server.faults
    faults.rate_bytes_per_s = 20_000  # a slow link: the two transfers take some seconds
    e2e.key(K.Key_M)
    e2e.wait(lambda: header.dump_number == 2, what="the transfer of the missed shot")
    assert header.title_label.text() == "Previous shot #0001" and w.shot_panel.dimmed
    assert header.older_label.text() == "Missed shot #0002 comes: F, B, L and N change #0002."
    e2e.wait(lambda: e2e.ctl.inject_shot("radar"), what="the simulator took the trigger")
    e2e.wait(lambda: w.last_number == 3, 30.0, "the start of shot 3")
    assert w.history.summary(3) is None
    assert header.older_label.text() == "Shot #0003 comes: F, B, L and N change #0003."
    e2e.key(K.Key_F)
    faults.rate_bytes_per_s = 0.0
    e2e.wait(lambda: len(w.history.summaries) == 3, 30.0, "the two records")
    reports = {s.number: s.false_trigger for s in w.history.summaries}
    assert reports == {1: False, 2: False, 3: True}
    assert w.shown_number == 3 and header.title_label.text() == "Shot #0003"
    assert not w.shot_panel.dimmed and not header.older_label.isVisible()
    e2e.key(K.Key_Escape)
    e2e.wait(lambda: not e2e.ctl.armed and e2e.arm.state == "idle", what="idle")


def test_the_play_screen_with_the_real_core(e2e: EndToEnd) -> None:
    """Issue #576: a shot without values, a shot with a failed check, a missed shot, an older
    record, the reference panel at 1366 x 768, and an empty play screen for the next session. The
    test cameras show no ball in flight. The shot with values: the played session of
    ``test_ui_shot_panel.py``. The continued session: ``test_ui_continue.py``."""
    e2e.live_analysis = True
    e2e.start_from_the_dialog("first")
    w = e2e.window
    panel, header, table = w.shot_panel, w.shot_header, w.history

    def result_of(number: int) -> Callable[[], bool]:
        return lambda: number in w.shot_data and not w.shot_data[number].pending

    e2e.arm_with_r()
    e2e.shot(1)
    e2e.wait(result_of(1), 30.0, "the result of shot 1")
    assert header.title_label.text() == "Shot #0001"
    assert "radar trigger" in header.info_label.text()
    assert w.capture_checks.verdict_text == "PASS"
    assert not panel.tiles_shown and panel.reason_box.headline == "Shot data: failed"
    assert "No ball image in the frame" in panel.reason_box.reason
    assert table.results()[0].startswith("NO RESULT: ")

    e2e.wait(lambda: e2e.arm.state == "armed", what="the next arm")
    e2e.sim.layers["b"].trigger_drop = 1.0
    e2e.shot(2)
    e2e.wait(result_of(2), 30.0, "the result of shot 2")
    assert w.capture_checks.verdict_text == "FAIL"
    assert ("FAIL", "frame_b", True) in w.checks_list.rows()
    assert table.results()[0].startswith("FAIL: no frame B")
    e2e.sim.layers["b"].trigger_drop = 0.0

    e2e.key(K.Key_M)
    e2e.wait(lambda: w.shown_number == 3, 30.0, "missed")
    assert header.title_label.text() == "Missed shot #0003"
    assert w.capture_checks.verdict_text == "MISSED" and table.results()[0] == "MISSED"
    assert panel.reason_box.reason == MISSED_TEXT and not panel.dimmed

    table.click(2)
    assert header.title_label.text() == "Shot #0001"
    assert "#0003" in header.older_label.text() and w.capture_checks.verdict_text == "PASS"
    table.click(0)

    e2e.key(K.Key_Escape)
    e2e.wait(lambda: not e2e.ctl.armed and e2e.arm.state == "idle", what="idle")
    lines = e2e.sent()
    e2e.key(K.Key_D)
    w.resize(1366, 768)
    process_events()
    assert (w.width(), w.height()) == (1366, 768) and w.reference_panel.isVisible()
    for part in (w.top_bar, panel, table, w.image_pair, w.capture_checks, w.radar_plot):
        corner = part.mapTo(w, QPoint(part.width(), part.height()))
        assert part.isVisible() and w.rect().contains(corner - QPoint(1, 1)), part
    assert not [line for line in e2e.sent()[len(lines) :] if is_arm_command(line)]

    assert w.end_session()
    e2e.wait(lambda: e2e.proxy.state == "none", 60.0, "the end of the session")
    e2e.start_from_the_dialog("second")
    assert table.row_texts() == [] and w.shot_data == {} and panel.number is None
    assert header.title_label.text() == "No record yet" and w.capture_checks.verdict_text == "-"


def test_end_the_session_from_the_menu_while_armed(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog()
    e2e.arm_with_r()
    e2e.window.end_action.trigger()
    e2e.wait(lambda: e2e.proxy.state == "none", 60.0, "session end")
    lines = e2e.sent()
    assert lines[-1] == "stop"
    assert lines.count("stop") >= 1 and not e2e.ctl.armed
    assert e2e.window.start_action.isEnabled()
    assert "The session ended." in " ".join(e2e.window.messages.entries())


# ---------------------------------------------------------------- the end paths (review)


def test_end_without_the_stop_of_the_window_sends_stop_last(e2e: EndToEnd) -> None:
    """Review ui-runtime 6: the menu test could not tell the Stop() of the window from the
    stop of the session end. Here the window sends no Stop(): the end itself sends it."""
    e2e.start_from_the_dialog()
    e2e.arm_with_r()
    stops = e2e.sent().count("stop")
    assert e2e.proxy.end_session()  # the proxy only: no Stop() of the window
    e2e.wait(lambda: e2e.proxy.state == "none", 60.0, "session end")
    lines = e2e.sent()
    assert lines[-1] == "stop" and lines.count("stop") == stops + 1
    assert not e2e.ctl.armed
    assert e2e.arm_text() == "Arm state not known (no session)"  # the stop was confirmed


def test_shutdown_ends_an_open_armed_session_with_stop_last(e2e: EndToEnd) -> None:
    """Review ui-runtime 6: ui/app.py shutdown() (the last guard after the event loop) with
    an open session and the real core."""
    from flopshot.ui import app as ui_app

    e2e.start_from_the_dialog()
    e2e.arm_with_r()
    ui_app.shutdown(e2e.proxy, 60.0)
    assert e2e.proxy.state == "none"
    assert e2e.sent()[-1] == "stop" and not e2e.ctl.armed
    assert e2e.folder is not None
    session = json.loads((e2e.folder / "session.json").read_text(encoding="utf-8"))
    assert session.get("end_utc")


def test_close_the_window_while_armed_with_the_real_core(e2e: EndToEnd) -> None:
    """Review ui-runtime 6: closeEvent with the real core: stop, end, then the close."""
    e2e.start_from_the_dialog()
    e2e.arm_with_r()
    assert not e2e.window.close()  # the window waits for the end of the session
    e2e.wait(lambda: e2e.proxy.state == "none", 60.0, "session end")
    e2e.wait(lambda: not e2e.window.isVisible(), 5.0, "window closed")
    assert e2e.sent()[-1] == "stop" and not e2e.ctl.armed


# ---------------------------------------------------------------- the session start (arm-recheck)


def test_a_new_session_stops_an_arm_that_a_crashed_app_left(e2e: EndToEnd) -> None:
    """Review arm-recheck finding 1: a crashed app (or an earlier session) can leave the
    strobe armed. The session sends stop first, and the window never shows "NOT ARMED" while
    the simulator is armed."""
    e2e.ctl.test_ready(300)  # armed before the session: no app sent this arm
    assert e2e.ctl.armed
    seen: list[tuple[str, bool]] = []
    e2e.proxy.events.arm_state.connect(lambda arm: seen.append((e2e.arm_text(), e2e.ctl.armed)))
    e2e.start_from_the_dialog()  # waits until the state is "idle" and the app can arm
    assert not e2e.ctl.armed
    # The link.log writer has its own thread: wait for the stop line in the file.
    e2e.wait(lambda: "stop" in e2e.sent(), what="stop in link.log")
    assert e2e.arm_lines() == []
    assert e2e.arm_text() == "NOT ARMED"
    assert seen and seen[0][0].startswith("MAYBE ARMED")
    assert not [text for text, armed in seen if armed and text.startswith("NOT ARMED")], seen
