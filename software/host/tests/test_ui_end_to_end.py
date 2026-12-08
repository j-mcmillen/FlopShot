"""The windows with the real CaptureApp, the simulated controller and the test cameras.

These are the only UI tests that arm: they use ``arm_sim_setup`` (arm commands permitted). Each
test checks the lines that the app sent in ``link.log`` (shot-record-format 6.3), and the
windows. The keys go to the main window as the user pushes them (QTest), so that the path of
design 11 (key, UserActivity, command, arm manager) is the path under test.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox
from test_core_safety import is_arm_command
from ui_rig import process_events, qapp

from flopshot.core import commands as cmd
from flopshot.core.app import CaptureApp
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import SimSetup
from flopshot.ui import preview_window, settings_window
from flopshot.ui.bridge import AppProxy
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences
from flopshot.ui.session_dialog import SessionDialog

K = Qt.Key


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

    def __init__(self, tmp_path: Path, sim: SimSetup) -> None:
        self.qt = qapp()
        self.sim = sim
        self.ctl = sim.server.controller
        self.tmp_path = tmp_path

        def factory(params: Any, listeners: Any) -> CaptureApp:
            transport = TcpTransport("127.0.0.1", sim.server.port)
            return CaptureApp(
                params,
                transport,
                sim.cameras,
                listeners=listeners,
                link_options={"reconnect_s": 0.2},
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

    def wait(self, condition: Callable[[], bool], timeout: float = 15.0, what: str = "") -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.proxy.drain()
            process_events()
            if condition():
                return
            time.sleep(0.02)
        pytest.fail(f"the condition did not become true: {what}")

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
        return self.window.status_row.arm_label.text()

    @property
    def arm(self) -> Any:
        return self.proxy.arm_state

    def start_from_the_dialog(self, name: str = "e2e") -> None:
        """Session, Start a session...: the dialog is filled by code and accepted."""

        def fill() -> None:
            (dialog,) = [d for d in self.window.findChildren(SessionDialog) if d.isVisible()]
            dialog.name_edit.setText(name)
            dialog.players_edit.setText("Justin, Pete")
            dialog.player_combo.setCurrentText("Justin")
            dialog.club_combo.setCurrentText("7i")
            dialog.location_edit.setText("garage")
            box = dialog.findChild(QDialogButtonBox)
            assert box is not None
            box.button(QDialogButtonBox.StandardButton.Ok).click()

        QTimer.singleShot(50, fill)
        self.window.start_action.trigger()
        self.wait(lambda: self.proxy.running, 30.0, "session running")
        self.folder = Path(self.proxy.session.folder)
        assert self.proxy.params.name == name and self.proxy.params.player == "Justin"
        self.wait(
            lambda: self.arm is not None and self.arm.can_arm and self.arm.state == "idle",
            what="the app can arm",
        )
        self.wait(
            lambda: all(
                s is not None and s.connected for s in self.window.status_row.cameras.values()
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
        for window in list(self.window.findChildren(settings_window.SettingsWindow)):
            window.close()
        for window in list(self.window.findChildren(preview_window.PreviewWindow)):
            window.close()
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
    assert len(shots) == 2 and e2e.window.verdict_bar.verdict_text == "PASS"
    assert e2e.window.image_pair.views["a"].has_image

    before = len(e2e.arm_lines())
    e2e.key(K.Key_C)  # a key other than R: one user extension
    e2e.wait(lambda: len(e2e.arm_lines()) == before + 1, what="user extension")
    assert e2e.arm_lines()[-1] == "ready 300"
    # An extension that is on its way absorbs the next key (core/arm.py): wait for its ack.
    e2e.settle(0.3)
    e2e.key(K.Key_R)  # R while armed: UserActivity + Ready, one extension only
    e2e.wait(lambda: len(e2e.arm_lines()) == before + 2, what="R extension")
    e2e.settle(0.3)
    assert len(e2e.arm_lines()) == before + 2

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


def test_preview_stops_refuses_r_and_restores_the_mode(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog()
    e2e.arm_with_r()
    before = len(e2e.sent())
    e2e.window.preview_action.trigger()
    preview = preview_window.find_preview(e2e.window)
    assert preview is not None
    e2e.wait(lambda: "stop" in e2e.sent()[before:], what="stop for the preview")
    e2e.wait(lambda: not e2e.ctl.armed, what="disarmed")
    e2e.wait(
        lambda: all(
            s is not None and s.mode == "stream" for s in e2e.window.status_row.cameras.values()
        ),
        what="stream mode",
    )
    e2e.wait(lambda: preview.feeds["a"].image is not None, what="a preview image")
    arms = len(e2e.arm_lines())
    e2e.window.activateWindow()
    e2e.key(K.Key_R)
    e2e.settle(0.5)
    assert len(e2e.arm_lines()) == arms and not e2e.ctl.armed
    assert "preview" in e2e.arm.reason and not e2e.arm.can_arm
    preview.close_button.click()
    e2e.wait(
        lambda: all(
            s is not None and s.mode == "trigger" for s in e2e.window.status_row.cameras.values()
        ),
        what="trigger mode again",
    )
    e2e.wait(lambda: e2e.arm.can_arm, what="can arm again")
    e2e.arm_with_r()


def test_settings_window_reads_and_changes_the_sim_settings(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog()
    e2e.window.settings_action.trigger()
    window = settings_window.find_settings(e2e.window)
    assert window is not None
    tab = window.controller_tab
    e2e.wait(lambda: "flash_count" in tab.editors, what="the editors")
    assert e2e.sent().count("get") >= 1
    sim = e2e.ctl.settings
    for name, editor in tab.editors.items():
        assert editor.value() == sim[name], name
    assert tab.range_labels["flash_count"].text() == "1 to 16"
    assert tab.range_labels["camera_sync"].text() == "strobe, delay"

    editor = tab.editors["flash_count"]
    editor.widget.setValue(4)  # type: ignore[attr-defined]
    tab.apply_button.click()
    e2e.wait(lambda: sim["flash_count"] == 4, what="set flash_count 4")
    e2e.wait(lambda: editor.baseline == 4 and not editor.changed(), what="new values")
    e2e.wait(lambda: e2e.after("set flash_count 4").count("get") >= 1, what="get after set")
    lines = e2e.sent()
    index = lines.index("set flash_count 4")
    assert "get" in lines[index + 1 :]
    assert [line for line in lines if line.startswith("set ")] == ["set flash_count 4"]

    window.send(cmd.ChangeSetting("flash_count", 99))  # outside the range: the sim refuses
    refusal = "Refused: flash_count must be from 1 to 16."
    e2e.wait(lambda: refusal in window.message_label.text(), what="the refusal text")
    assert refusal in tab.status.text()
    e2e.wait(lambda: "set flash_count 99" in e2e.sent(), what="set flash_count 99")
    assert sim["flash_count"] == 4 and editor.value() == 4
    assert e2e.arm_lines() == []


def test_bench_arm_from_the_settings_window(e2e: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> None:
    e2e.start_from_the_dialog()
    e2e.window.settings_action.trigger()
    window = settings_window.find_settings(e2e.window)
    assert window is not None
    strobe = window.strobe_tab
    assert strobe.bench_button.isEnabled()  # IDLE and can arm, from the last ArmState
    questions: list[str] = []
    answer = [QMessageBox.StandardButton.No]

    def fake_warning(*args: Any, **kwargs: Any) -> QMessageBox.StandardButton:
        questions.append(args[2])
        return answer[0]

    monkeypatch.setattr(QMessageBox, "warning", fake_warning)
    strobe.seconds.setValue(20)
    strobe.bench_button.click()
    e2e.settle(0.5)
    assert len(questions) == 1 and e2e.arm_lines() == [] and not e2e.ctl.armed

    answer[0] = QMessageBox.StandardButton.Yes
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
    strobe.stop_button.click()
    e2e.wait(lambda: not e2e.ctl.armed and e2e.sent()[-1] == "stop", what="stop")


def test_missed_shot_key_dumps_and_adds_a_missed_record(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog()
    progress: list[Any] = []
    e2e.proxy.events.dump_progress.connect(progress.append)
    e2e.key(K.Key_M)
    e2e.wait(lambda: any(s.kind == "missed" for s in e2e.window.history.summaries), 30.0, "missed")
    assert progress, "no DumpProgress before the record"
    (missed,) = [s for s in e2e.window.history.summaries if s.kind == "missed"]
    assert e2e.window.history.button_texts()[0].startswith(missed.strip_text())
    assert e2e.window.verdict_bar.verdict_text == "MISSED"
    assert e2e.window.verdict_bar.dump_number is None
    e2e.wait(lambda: any(line.startswith("dump") for line in e2e.sent()), what="dump")
    assert e2e.arm_lines() == []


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
