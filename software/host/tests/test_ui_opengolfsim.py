"""The section OpenGolfSim of the page Settings (ui/opengolfsim_panel.py, issue #61).

Qt runs offscreen. Most tests use the main window over the fake app (``ui_rig.UiRig``): the
test emits ``OpenGolfSimStatus`` as the core does. The last test uses the real ``CaptureApp``
with the simulated controller and a fake OpenGolfSim server on a free port: no test sends
anything to port 3111.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from test_opengolfsim_integration import _shot_record
from ui_rig import UiRig, process_events, qapp

from flopshot.core import commands as cmd
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.outputs import OpenGolfSimStatus
from flopshot.link.transport import TcpTransport
from flopshot.output.integration import OpenGolfSimBridge, OpenGolfSimShotOutcome
from flopshot.output.opengolfsim import OpenGolfSimShot, SendKind, SendResult
from flopshot.output.shotvalues import NOTE_HLA_ZERO, NOTE_SPIN_MODEL
from flopshot.runner.simulate import SimSetup
from flopshot.ui import opengolfsim_settings as ogs
from flopshot.ui.app import AppOptions, start_opengolfsim
from flopshot.ui.bridge import AppProxy
from flopshot.ui.main_window import MainWindow
from flopshot.ui.opengolfsim_panel import OpenGolfSimBox
from flopshot.ui.page_frame import Page
from flopshot.ui.preferences import Preferences
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.settings_page import SettingsPage

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

EXAMPLE_ANALYSIS = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "examples"
    / "shot-record"
    / "2026-12-20_143005_example"
    / "records"
    / "0001_shot"
    / "analysis.json"
)


def status(
    state: str,
    *,
    enabled: bool = True,
    connected: bool = False,
    text: str = "",
    host: str = "127.0.0.1",
    port: int = 3111,
    **kwargs: Any,
) -> OpenGolfSimStatus:
    """An ``OpenGolfSimStatus`` as the core sends it."""
    return OpenGolfSimStatus(1, enabled, connected, host, port, state, text, **kwargs)


def ogs_commands(rig: UiRig) -> list[Any]:
    return [
        c for c in rig.fake_app.commands if isinstance(c, cmd.SetOpenGolfSim | cmd.TestOpenGolfSim)
    ]


def open_tab(window: MainWindow) -> OpenGolfSimBox:
    window.open_opengolfsim()
    process_events()
    page = window.settings_page
    assert window.page is Page.SETTINGS and page.section is SectionKey.OPENGOLFSIM
    assert page.opengolfsim is not None
    return page.opengolfsim


def apply(tab: OpenGolfSimBox) -> None:
    """The switches are settings: they wait for Apply of the page."""
    page = tab.page
    assert isinstance(page, SettingsPage) and page.bar.apply_button.isEnabled()
    page.bar.apply_button.click()
    process_events()


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def connect(tab: OpenGolfSimBox, host: str = "127.0.0.1", port: str = "3111") -> None:
    tab.host.setText(host)
    tab.port.setText(port)
    tab.connect_button.click()
    process_events()


# ---------------------------------------------------------------- start and the controls


def test_the_tab_starts_off_with_the_defaults_and_the_app_connects_by_itself_never(
    rig: UiRig,
) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    assert ogs_commands(rig) == []  # no automatic connect without --opengolfsim
    assert tab.host.text() == "127.0.0.1"
    assert tab.port.text() == "3111"
    assert tab.connect_button.text() == "Connect"
    assert not tab.connect_button.isChecked()
    assert tab.badge.text() == "OFF"
    assert tab.estimated.isChecked()  # most shots are estimated today
    assert "estimated" in tab.rows["allow_estimated"].help_label.text()
    assert tab.spin.currentText() == "Do not send"
    assert not tab.spin_rpm.isEnabled()
    assert not tab.test_button.isEnabled()
    # The app analyses each shot (issue #90): the note "live shots are not sent yet" is gone.
    assert tab.findChild(type(tab.badge), "ogs_live_note") is None
    assert "Select a club" in tab.rows["spin_if_none"].help_label.text()


def test_connect_sends_the_config_of_the_fields_and_disconnect_turns_it_off(
    rig: UiRig,
) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    tab.estimated.setChecked(False)
    tab.spin.setCurrentIndex(tab.spin.findData("default"))
    assert tab.spin_rpm.isEnabled()
    tab.spin_rpm.setValue(2800)
    apply(tab)
    connect(tab, " localhost ", "4000")
    (sent,) = [c for c in ogs_commands(rig) if c.config.enabled]
    config = sent.config
    assert (config.host, config.port) == ("localhost", 4000)
    assert config.allow_estimated is False
    assert config.spin_if_none == "default"
    assert config.spin_default_rpm == 2800.0
    assert tab.connect_button.text() == "Disconnect"
    assert tab.connect_button.isChecked()
    assert not tab.host.isEnabled() and not tab.port.isEnabled()  # locked while on
    assert tab.badge.text() == "CONNECTING"

    rig.clear_sent()
    tab.connect_button.click()
    process_events()
    (off,) = ogs_commands(rig)
    assert isinstance(off, cmd.SetOpenGolfSim) and off.config.enabled is False
    assert (off.config.host, off.config.port) == ("localhost", 4000)
    assert tab.connect_button.text() == "Connect"
    assert tab.host.isEnabled()
    assert tab.badge.text() == "OFF"


@pytest.mark.parametrize(
    ("host", "port", "words"),
    [
        ("127.0.0.1", "abc", "port"),
        ("127.0.0.1", "0", "port"),
        ("127.0.0.1", "70000", "port"),
        ("127.0.0.1", "", "port"),
        ("   ", "3111", "host"),
    ],
)
def test_a_bad_host_or_port_sends_nothing_and_shows_the_error(
    rig: UiRig, host: str, port: str, words: str
) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab, host, port)
    assert ogs_commands(rig) == []
    assert words in tab.field_error.text()
    assert "Nothing is sent" in tab.field_error.text()
    assert not tab.field_error.isHidden()
    assert tab.connect_button.text() == "Connect"
    assert not tab.connect_button.isChecked()
    # A good value then goes, and the error goes away.
    connect(tab)
    assert len(ogs_commands(rig)) == 1
    assert tab.field_error.text() == ""
    assert tab.field_error.isHidden()


@pytest.mark.parametrize("port", ["abc", "0", "70000", "²", "٣١١١", "3111.0", "-1", "1e3"])
def test_a_bad_port_gives_a_plain_text_and_not_a_python_message(rig: UiRig, port: str) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab, "127.0.0.1", port)
    assert ogs_commands(rig) == []
    assert tab.field_error.text() == "The port is a number from 1 to 65535. Nothing is sent."
    with pytest.raises(ValueError, match=r"^The port is a number from 1 to 65535$"):
        ogs.parse_endpoint("127.0.0.1", port)
    assert ogs.parse_endpoint("127.0.0.1", " 65535 ") == ("127.0.0.1", 65535)


def test_typing_in_the_rpm_field_sends_one_command_with_the_whole_number(rig: UiRig) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    tab.spin.setCurrentIndex(tab.spin.findData("default"))
    apply(tab)
    connect(tab)
    rig.clear_sent()
    tab.spin_rpm.setFocus()
    tab.spin_rpm.lineEdit().selectAll()
    QTest.keyClicks(tab.spin_rpm, "4200")
    process_events()
    assert ogs_commands(rig) == []  # no part of the number (4, 42, 420) goes
    QTest.keyClick(tab.spin_rpm, Qt.Key.Key_Return)
    process_events()
    assert ogs_commands(rig) == []  # Enter commits the number, Apply sends it
    apply(tab)
    (sent,) = ogs_commands(rig)
    assert sent.config.spin_default_rpm == 4200.0
    rig.clear_sent()
    QTest.keyClick(tab.spin_rpm, Qt.Key.Key_Up)
    apply(tab)
    (up,) = ogs_commands(rig)
    assert up.config.spin_default_rpm == 4300.0


def test_a_switch_while_connected_sends_the_new_rule_at_apply(rig: UiRig) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab, "127.0.0.1", "3999")
    rig.clear_sent()
    tab.estimated.setChecked(False)
    process_events()
    assert ogs_commands(rig) == []
    apply(tab)
    tab.spin.setCurrentIndex(tab.spin.findData("zero"))
    apply(tab)
    first, second = ogs_commands(rig)
    assert first.config.enabled and first.config.allow_estimated is False
    assert second.config.spin_if_none == "zero"
    # The endpoint stays: the output keeps its connection (OpenGolfSimBridge.configure).
    assert {(c.config.host, c.config.port) for c in (first, second)} == {("127.0.0.1", 3999)}
    assert not tab.spin_rpm.isEnabled()


def test_a_switch_while_off_sends_nothing(rig: UiRig) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    tab.estimated.setChecked(False)
    tab.spin.setCurrentIndex(tab.spin.findData("default"))
    apply(tab)
    assert ogs_commands(rig) == []
    assert rig.window.opengolfsim.settings.spin_if_none == "default"  # for Connect


# ---------------------------------------------------------------- the status area


def test_the_status_area_shows_each_connection_state_and_the_test_button_follows(
    rig: UiRig,
) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab)
    rig.emit(status("connecting", text="OpenGolfSim 127.0.0.1:3111: connecting..."))
    assert tab.badge.text() == "CONNECTING"
    assert not tab.test_button.isEnabled()

    rig.emit(status("connected", connected=True, text="OpenGolfSim connected (127.0.0.1:3111)."))
    assert tab.badge.text() == "CONNECTED"
    assert "Connected to OpenGolfSim at 127.0.0.1:3111" in tab.detail.text()
    assert tab.test_button.isEnabled()

    text = "OpenGolfSim disconnected: connection refused."
    rig.emit(status("disconnected", text=text, last_error=text))
    assert tab.badge.text() == "DISCONNECTED"
    assert "connection refused" in tab.detail.text()
    assert "tries again" in tab.detail.text()
    assert "15 s" in tab.detail.text()
    assert not tab.test_button.isEnabled()
    assert tab.error.text() == text

    rig.emit(status("connected", connected=True))
    assert tab.test_button.isEnabled()
    # A send failure that loses the connection ("error", not connected) shows it as lost.
    failed = "OpenGolfSim: send failed (not sent): connection reset."
    rig.emit(status("error", text=failed, last_error=failed))
    assert tab.badge.text() == "DISCONNECTED"
    assert not tab.test_button.isEnabled()

    tab.connect_button.click()  # Disconnect
    rig.emit(status("disabled", enabled=False, text="OpenGolfSim output is off."))
    assert tab.badge.text() == "OFF"
    assert not tab.test_button.isEnabled()


def test_the_badge_colour_is_the_style_of_the_app(rig: UiRig) -> None:
    from flopshot.ui import style

    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    assert style.MUTED in tab.badge.styleSheet()
    connect(tab)
    assert style.WARNING in tab.badge.styleSheet()
    rig.emit(status("connected", connected=True))
    assert style.OK in tab.badge.styleSheet()
    rig.emit(status("disconnected", text="OpenGolfSim disconnected: timed out."))
    assert style.FAIL in tab.badge.styleSheet()


def test_the_test_shot_goes_only_while_connected_and_its_values_are_shown(rig: UiRig) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab)
    rig.clear_sent()
    assert rig.window.opengolfsim.send_test_shot() is False  # not connected yet
    assert ogs_commands(rig) == []
    assert "not connected" in tab.notice.text()

    rig.emit(status("connected", connected=True))
    assert "real shot" in tab.test_button.toolTip()
    tab.test_button.click()
    process_events()
    (test,) = ogs_commands(rig)
    assert isinstance(test, cmd.TestOpenGolfSim)
    assert test.shot == ogs.TEST_SHOT
    # The click only queues the shot: the outcome comes with the status.
    assert tab.notice.text().startswith("Test shot queued.")
    assert "real shot" in tab.notice.text()
    shown = "150.0 mph (67.1 m/s), VLA 12.5°, HLA 0.0°, spin 2500 rpm, spin axis 0.0°"
    assert shown in tab.findChild(type(tab.badge), "ogs_test_text").text()

    sent = outcome(ogs.TEST_SHOT, None, test_number=1)
    rig.emit(status("sent", connected=True, last_sent_shot=sent, last_test_shot=sent))
    assert tab.last_shot.text() == f"Test shot: {shown}. OpenGolfSim: shot echoed."
    assert tab.notice.text() == "Test shot sent. OpenGolfSim: shot echoed."
    result = {"carry": 212.2, "total": 230.6, "lateral": 0.0}
    rig.emit(
        status("sent", connected=True, last_sent_shot=sent, last_test_shot=sent, last_result=result)
    )
    assert tab.result.text() == "carry 212.2, total 230.6, lateral 0"


#: The result of a shot that OpenGolfSim answers with its echo.
ECHOED = SendResult(SendKind.SENT, "sent: shot echoed", "shot echoed")


def outcome(
    shot: OpenGolfSimShot,
    record: int | None,
    notes: tuple[str, ...] = (),
    *,
    result: SendResult = ECHOED,
    test_number: int = 0,
) -> OpenGolfSimShotOutcome:
    """An ``OpenGolfSimShotOutcome`` as the bridge gives it."""
    return OpenGolfSimShotOutcome(shot, record, notes, result, test_number)


def test_a_sent_record_shows_the_values_and_the_notes_of_that_shot(rig: UiRig) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab)
    notes = (NOTE_HLA_ZERO, NOTE_SPIN_MODEL)
    # The example shot with its direction not measured: HLA 0 and the note go together.
    shot = OpenGolfSimShot(117.0, 17.8, 0.0, 7100.0, 0.0)
    rig.emit(
        status("sent", connected=True, last_sent_record=3, last_sent_shot=outcome(shot, 3, notes))
    )
    text = tab.last_shot.text()
    assert text.startswith("Record 3: 117.0 mph (52.3 m/s), VLA 17.8°, HLA 0.0°, spin 7100 rpm")
    assert "direction not measured: sent as 0" in text
    assert "spin model" in text
    assert "OpenGolfSim: shot echoed" in text


class HeldOutput:
    """An output for a real ``OpenGolfSimBridge`` that sends nothing: the test gives the outcome
    of each shot (``deliver``), as the worker does later."""

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        self.on_shot_status = kwargs["on_shot_status"]
        self.shots: list[tuple[object, Any]] = []

    def start(self) -> None:
        pass

    def submit(self, shot: Any, *, token: object = None) -> object:
        self.shots.append((token, shot))
        return token

    def set_device_status(self, _status: str) -> None:
        pass

    def flush(self, timeout_s: float = 2.0) -> bool:
        return True

    def close(self, timeout_s: float | None = None) -> bool:
        return True

    def deliver(self, result: SendResult = ECHOED) -> None:
        token, _shot = self.shots.pop(0)
        self.on_shot_status(token, result)


def bridge_for_tab(rig: UiRig) -> tuple[OpenGolfSimBridge, list[HeldOutput]]:
    """A real bridge with the configuration that the tab sent; its statuses go to the window
    as the core sends them."""
    config = [c for c in ogs_commands(rig) if isinstance(c, cmd.SetOpenGolfSim)][-1].config
    outputs: list[HeldOutput] = []

    def factory(*args: Any, **kwargs: Any) -> HeldOutput:
        outputs.append(HeldOutput(*args, **kwargs))
        return outputs[-1]

    def on_status(snap: Any) -> None:
        names = [f.name for f in dataclasses.fields(snap) if f.name != "sequence"]
        values = {name: getattr(snap, name) for name in names}
        rig.emit(OpenGolfSimStatus(1, **values))

    return OpenGolfSimBridge(config, on_status=on_status, output_factory=factory), outputs


def write_analysis(folder: Path, data: dict[str, Any]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "analysis.json").write_text(json.dumps(data), encoding="utf-8")
    return folder


@pytest.mark.parametrize("change", ["default spin", "switch off", "file replaced"])
def test_last_shot_sent_shows_what_went_after_a_change_of_the_settings_or_the_file(
    rig: UiRig, tmp_path: Path, change: str
) -> None:
    """The review cases of #184: a change after the send does not change the shown values."""
    rig.start(mode="opengolfsim")
    session = tmp_path / "session"
    rig.fake_app.session = SimpleNamespace(folder=session)
    tab = open_tab(rig.window)
    tab.spin.setCurrentIndex(tab.spin.findData("default"))
    tab.spin_rpm.setValue(3000)
    apply(tab)
    connect(tab)
    bridge, outputs = bridge_for_tab(rig)
    try:
        rig.emit(status("connected", connected=True))
        data = json.loads(EXAMPLE_ANALYSIS.read_text(encoding="utf-8"))
        data["shot"]["spin_rate_rpm"] = {
            "value": None,
            "uncertainty": None,
            "status": "none",
            "confidence": None,
            "method": None,
        }
        folder = write_analysis(session / "records" / "0003_shot", data)
        assert bridge.on_analysis_written(_shot_record(3), folder) is True
        (output,) = outputs
        # The change comes between the send and its outcome (the answer of OpenGolfSim).
        if change == "default spin":
            tab.spin_rpm.setValue(5000)
            apply(tab)
        elif change == "switch off":
            tab.estimated.setChecked(False)
            apply(tab)
        else:
            data["shot"]["ball_speed_mps"]["value"] = 70.0
            write_analysis(folder, data)
        process_events()
        output.deliver()
        text = tab.last_shot.text()
        sent = "Record 3: 117.0 mph (52.3 m/s), VLA 17.8°, HLA -1.6°, spin 3000 rpm"
        assert text.startswith(sent), text
        assert "no spin rate: sent the default 3000 rpm" in text
        assert "values not known" not in text
        # A later status (the result of OpenGolfSim) keeps the shot that went.
        rig.emit(status("sent", connected=True, last_sent_shot=bridge.snapshot().last_sent_shot))
        assert tab.last_shot.text() == text
    finally:
        bridge.close()


@pytest.mark.parametrize(
    ("result", "answer", "notice"),
    [
        (ECHOED, "shot echoed", "Test shot sent. OpenGolfSim: shot echoed."),
        (
            SendResult(SendKind.SENT, "sent: Shot received.", "Shot received."),
            "Shot received",
            "Test shot sent. OpenGolfSim: Shot received.",
        ),
        (
            SendResult(SendKind.SENT, "sent (no acknowledgement)", "no acknowledgement"),
            "no acknowledgement",
            "Test shot sent. OpenGolfSim: no acknowledgement.",
        ),
        # The text starts as the text of a sent shot: the kind decides, not the text.
        (
            SendResult(SendKind.REFUSED, "sent: a text of the server"),
            "",
            "Test shot not sent: sent: a text of the server.",
        ),
        (
            SendResult(SendKind.NOT_SENT, "send failed (not sent): timed out"),
            "",
            "Test shot not sent: send failed (not sent): timed out.",
        ),
    ],
)
def test_the_tab_reads_the_answer_from_the_result_of_the_send(
    result: SendResult, answer: str, notice: str
) -> None:
    assert ogs.answer_of(result) == answer
    assert ogs.result_of_test_shot(outcome(ogs.TEST_SHOT, None, result=result)) == notice
    if result.sent:
        text = ogs.shot_text(outcome(ogs.TEST_SHOT, None, result=result))
        assert text.endswith(f" OpenGolfSim: {answer}.")


def test_a_refused_shot_shows_its_reason(rig: UiRig) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab)
    assert tab.refusal.text() == "none"
    no_spin = "OpenGolfSim record 4 not sent: the spin rate is none: no spin: select a club."
    rig.emit(status("skipped", connected=True, text=no_spin, last_refusal=no_spin))
    assert tab.refusal.text() == no_spin
    assert tab.badge.text() == "CONNECTED"  # a refusal does not change the connection
    no_file = "OpenGolfSim record 5 not sent: no live analysis result (analysis.json)."
    rig.emit(status("skipped", connected=True, text=no_file, last_refusal=no_file))
    assert tab.refusal.text() == no_file


@pytest.mark.parametrize(
    ("host", "remote"),
    [
        ("127.0.0.1", False),
        ("localhost", False),
        ("::1", False),
        ("127.0.0.5", False),
        ("192.168.1.20", True),
        ("golf-pc", True),
    ],
)
def test_a_host_that_is_not_this_computer_gives_a_warning_but_is_not_blocked(
    rig: UiRig, host: str, remote: bool
) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    tab.host.setText(host)
    process_events()
    assert tab.remote.isHidden() is not remote
    assert "another computer" in tab.remote.text()
    connect(tab, host, "3111")
    (sent,) = ogs_commands(rig)
    assert sent.config.host == host


# ---------------------------------------------------------------- sessions, store and option


def test_connect_without_a_session_waits_for_the_session(rig: UiRig) -> None:
    tab = open_tab(rig.window)
    connect(tab)
    assert tab.badge.text() == "NO SESSION"
    assert "connects when a session starts" in tab.detail.text()
    rig.start(mode="opengolfsim")
    (sent,) = ogs_commands(rig)
    assert sent.config.enabled
    assert tab.badge.text() == "CONNECTING"


def test_the_output_stays_on_for_the_next_session_of_the_run(rig: UiRig) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab)
    rig.emit(status("connected", connected=True))
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert tab.badge.text() == "NO SESSION"
    rig.start("second", mode="opengolfsim")
    (sent,) = ogs_commands(rig)
    assert sent.config.enabled


def test_the_last_error_goes_when_the_connection_is_back(rig: UiRig) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab)
    lost = "OpenGolfSim disconnected: connection refused."
    rig.emit(status("disconnected", text=lost, last_error=lost))
    assert tab.error.text() == lost
    # The snapshot keeps its last error; the connection is back: the old error is over.
    rig.emit(status("connected", connected=True, last_error=lost))
    assert tab.error.text() == "none"
    rig.emit(status("sent", connected=True, last_error=lost))
    assert tab.error.text() == "none"
    again = "OpenGolfSim disconnected: closed by OpenGolfSim."
    rig.emit(status("disconnected", text=again, last_error=again))
    assert tab.error.text() == again


def test_the_texts_of_the_status_area_are_cleared_at_a_new_session(rig: UiRig) -> None:
    rig.start(mode="opengolfsim")
    tab = open_tab(rig.window)
    connect(tab)
    shot = outcome(ogs.TEST_SHOT, None, test_number=1)
    refusal = "OpenGolfSim record 4 not sent: the spin rate is none: no spin: select a club."
    error = "OpenGolfSim: send failed: timed out."
    rig.emit(
        status(
            "error",
            connected=True,
            last_sent_shot=shot,
            last_test_shot=shot,
            last_refusal=refusal,
            last_error=error,
            last_result={"carry": 212.2},
        )
    )
    assert tab.last_shot.text().startswith("Test shot")
    assert (tab.refusal.text(), tab.error.text()) == (refusal, error)
    assert tab.notice.text().startswith("Test shot sent")
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    rig.start("second", mode="opengolfsim")
    assert tab.last_shot.text() == "No shot sent yet."
    assert tab.refusal.text() == "none"
    assert tab.error.text() == "none"
    assert tab.result.text() == "none yet"
    assert tab.notice.text() == ""
    # The new output counts its test shots from 1 again: its first outcome is shown.
    timed_out = SendResult(SendKind.NOT_SENT, "send failed (not sent): timed out")
    failed = outcome(ogs.TEST_SHOT, None, result=timed_out, test_number=1)
    rig.emit(status("error", last_test_shot=failed))
    assert tab.notice.text() == "Test shot not sent: send failed (not sent): timed out."
    assert tab.last_shot.text() == "No shot sent yet."  # a shot that did not go is not "sent"


def test_the_option_values_are_used_but_never_stored(tmp_path: Path) -> None:
    with UiRig(tmp_path) as rig:
        tab = open_tab(rig.window)
        tab.spin.setCurrentIndex(tab.spin.findData("zero"))
        apply(tab)
        connect(tab, "localhost", "4100")  # the user stores localhost:4100
        tab.connect_button.click()  # Disconnect
        process_events()
    with UiRig(tmp_path) as rig:
        options = AppOptions(
            sim=True, opengolfsim=True, opengolfsim_host="10.9.9.9", opengolfsim_port=4002
        )
        start_opengolfsim(rig.window, options)
        tab = open_tab(rig.window)
        assert (tab.host.text(), tab.port.text()) == ("10.9.9.9", "4002")  # in use
        tab.estimated.setChecked(False)  # a switch is stored, with the stored host and port
        apply(tab)
        rig.start(mode="opengolfsim")
        sent = [c for c in ogs_commands(rig) if c.config.enabled][-1]
        assert (sent.config.host, sent.config.port) == ("10.9.9.9", 4002)
        assert sent.config.allow_estimated is False
    stored = ogs.settings_from_text(
        QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat).value(ogs.STORE_KEY)
    )
    assert (stored.host, stored.port) == ("localhost", 4100)
    assert stored.allow_estimated is False and stored.spin_if_none == "zero"
    with UiRig(tmp_path) as rig:  # the next start without the option
        start_opengolfsim(rig.window, AppOptions(sim=True))
        tab = open_tab(rig.window)
        assert (tab.host.text(), tab.port.text()) == ("localhost", "4100")
        assert not rig.window.opengolfsim.wanted


@pytest.mark.parametrize("source", ["option", "store"])
def test_the_option_with_a_remote_host_gives_a_warning_in_the_main_window(
    tmp_path: Path, source: str
) -> None:
    if source == "store":
        store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
        store.setValue(ogs.STORE_KEY, ogs.settings_to_text(ogs.OgsSettings(host="192.168.1.20")))
        store.sync()
        del store
    with UiRig(tmp_path) as rig:
        host = "192.168.1.20" if source == "store" else None
        option_host = None if source == "store" else "golf-pc"
        start_opengolfsim(
            rig.window, AppOptions(sim=True, opengolfsim=True, opengolfsim_host=option_host)
        )
        warnings = [e for e in rig.window.messages.entries() if "WARNING" in e]
        where = f"{host or 'golf-pc'}:3111"
        assert len(warnings) == 1
        assert where in warnings[0] and "another computer" in warnings[0]


def test_the_option_with_this_computer_gives_no_remote_warning(rig: UiRig) -> None:
    start_opengolfsim(rig.window, AppOptions(sim=True, opengolfsim=True, opengolfsim_host="::1"))
    assert not [e for e in rig.window.messages.entries() if "another computer" in e]


def test_the_settings_are_stored_but_never_the_on_state(tmp_path: Path) -> None:
    with UiRig(tmp_path) as first:
        first.start(mode="opengolfsim")
        tab = open_tab(first.window)
        tab.estimated.setChecked(False)
        tab.spin.setCurrentIndex(tab.spin.findData("default"))
        tab.spin_rpm.setValue(3500)
        apply(tab)
        connect(tab, "192.168.1.20", "4100")
        assert first.window.opengolfsim.wanted
    stored = json.loads(
        str(QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat).value(ogs.STORE_KEY))
    )
    assert "enabled" not in stored and "wanted" not in stored
    with UiRig(tmp_path) as second:  # the same store: the next start of the app
        second.start(mode="opengolfsim")
        assert ogs_commands(second) == []
        tab = open_tab(second.window)
        assert (tab.host.text(), tab.port.text()) == ("192.168.1.20", "4100")
        assert not tab.estimated.isChecked()
        assert tab.spin.currentData() == "default"
        assert tab.spin_rpm.value() == 3500
        assert tab.connect_button.text() == "Connect"
        assert tab.badge.text() == "OFF"


def test_damaged_stored_settings_give_the_defaults() -> None:
    assert ogs.settings_from_text("{not json") == ogs.OgsSettings()
    bad = json.dumps({"host": "", "port": 0, "spin_if_none": "x", "spin_default_rpm": 99999})
    assert ogs.settings_from_text(bad) == ogs.OgsSettings()


def test_the_option_opengolfsim_shows_the_output_on_and_connects_at_the_session_start(
    rig: UiRig,
) -> None:
    start_opengolfsim(rig.window, AppOptions(sim=True, opengolfsim=True, opengolfsim_port=4002))
    tab = open_tab(rig.window)
    assert tab.connect_button.text() == "Disconnect"
    assert tab.port.text() == "4002"
    assert tab.badge.text() == "NO SESSION"
    assert any("--opengolfsim" in str(e) for e in rig.window.messages.entries())
    rig.start(mode="opengolfsim")
    (sent,) = ogs_commands(rig)
    assert sent.config.enabled and (sent.config.host, sent.config.port) == ("127.0.0.1", 4002)
    rig.emit(status("connected", connected=True, port=4002))
    assert tab.badge.text() == "CONNECTED"
    assert tab.test_button.isEnabled()


def test_without_the_option_nothing_is_sent_at_the_session_start(rig: UiRig) -> None:
    start_opengolfsim(rig.window, AppOptions(sim=True))
    rig.start(mode="opengolfsim")
    assert ogs_commands(rig) == []
    assert not rig.window.opengolfsim.wanted


def test_the_entry_point_checks_the_opengolfsim_options(capsys: pytest.CaptureFixture[str]) -> None:
    from flopshot.__main__ import build_parser, ignored_options, main

    with pytest.raises(SystemExit) as exit_info:
        main(["--sim", "--opengolfsim", "--opengolfsim-port", "0"])
    assert exit_info.value.code == 2
    assert "--opengolfsim-host/--opengolfsim-port" in capsys.readouterr().err
    args = build_parser().parse_args(["--sim", "--opengolfsim-host", "10.0.0.2"])
    assert any("ignored without --opengolfsim" in t for t in ignored_options(args))


# ---------------------------------------------------------------- the full round


class FakeOpenGolfSim:
    """A TCP server on a free port that answers as OpenGolfSim: the echo of each shot."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.sock.settimeout(0.05)
        self.port = int(self.sock.getsockname()[1])
        self.messages: list[dict[str, Any]] = []
        self.opened = 0
        self.closed = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with self._lock:
                self.opened += 1
            threading.Thread(target=self._read, args=(conn,), daemon=True).start()

    def _read(self, conn: socket.socket) -> None:
        buf = b""
        with conn:
            conn.settimeout(0.05)
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except TimeoutError:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    message = json.loads(line)
                    with self._lock:
                        self.messages.append(message)
                    if message.get("type") == "shot":
                        echo = {"type": "shot", "shot": message["shot"]}
                        conn.sendall(json.dumps(echo).encode() + b"\n")
        with self._lock:
            self.closed += 1

    def shots(self) -> list[dict[str, Any]]:
        with self._lock:
            return [m for m in self.messages if m.get("type") == "shot"]

    def close(self) -> None:
        self._stop.set()
        self.sock.close()
        self._thread.join(2.0)


def wait_for(
    proxy: AppProxy, condition: Callable[[], bool], what: str, timeout: float = 15.0
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proxy.drain()
        process_events()
        if condition():
            return
        time.sleep(0.02)
    pytest.fail(f"not true after {timeout} s: {what}")


@contextlib.contextmanager
def real_window(tmp_path: Path, sim_setup: SimSetup) -> Iterator[tuple[MainWindow, AppProxy]]:
    """The main window over the real ``CaptureApp`` (simulated controller), session running."""
    qapp()

    def factory(params: Any, listeners: Any) -> CaptureApp:
        transport = TcpTransport("127.0.0.1", sim_setup.server.port)
        return CaptureApp(
            params,
            transport,
            sim_setup.cameras,
            listeners=listeners,
            link_options={"reconnect_s": 0.2},
        )

    proxy = AppProxy(factory, autostart_timer=False)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(proxy, Preferences(), store=store, data_root=tmp_path)
    window.confirm = lambda text: True  # type: ignore[method-assign]
    window.show()
    try:
        params = SessionParams(
            "ogs",
            tmp_path,
            players=("Jordan",),
            club="7i",
            player="Jordan",
            mode="opengolfsim",
        )
        assert window.start_with(params, Preferences(players=["Jordan"]))
        wait_for(proxy, lambda: proxy.running, "session running", 60.0)
        yield window, proxy
    finally:
        if proxy.state == "running":
            window.send_stop()
            proxy.end_session()
        proxy.wait_worker(60.0)
        proxy.drain()
        window.close_after_end = False
        window.close()
        qapp().removeEventFilter(window)
        window.deleteLater()
        process_events()


def test_a_test_shot_to_a_server_that_is_gone_shows_why_it_was_not_sent(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    server = FakeOpenGolfSim()
    try:
        with real_window(tmp_path, sim_setup) as (window, proxy):
            tab = open_tab(window)
            connect(tab, "127.0.0.1", str(server.port))
            wait_for(proxy, lambda: tab.badge.text() == "CONNECTED", "CONNECTED in the tab")
            server.close()  # OpenGolfSim is gone; the tab has not seen it yet (no drain)
            time.sleep(0.3)
            assert tab.test_button.isEnabled()
            tab.test_button.click()
            assert tab.notice.text().startswith("Test shot queued.")
            wait_for(
                proxy,
                lambda: tab.notice.text().startswith("Test shot not sent: send failed"),
                "the reason of the test shot that did not go",
            )
            assert tab.last_shot.text() == "No shot sent yet."
            assert server.shots() == []
            tab.connect_button.click()  # Disconnect: the notice goes
            process_events()
            assert tab.notice.text() == ""
    finally:
        server.close()


def test_connect_test_shot_and_disconnect_with_the_real_core_and_a_fake_server(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    qapp()
    server = FakeOpenGolfSim()

    def factory(params: Any, listeners: Any) -> CaptureApp:
        transport = TcpTransport("127.0.0.1", sim_setup.server.port)
        return CaptureApp(
            params,
            transport,
            sim_setup.cameras,
            listeners=listeners,
            link_options={"reconnect_s": 0.2},
        )

    proxy = AppProxy(factory, autostart_timer=False)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(proxy, Preferences(), store=store, data_root=tmp_path)
    window.confirm = lambda text: True  # type: ignore[method-assign]
    window.show()
    try:
        params = SessionParams(
            "ogs",
            tmp_path,
            players=("Jordan",),
            club="7i",
            player="Jordan",
            mode="opengolfsim",
        )
        assert window.start_with(params, Preferences(players=["Jordan"]))
        wait_for(proxy, lambda: proxy.running, "session running", 60.0)
        tab = open_tab(window)
        assert server.opened == 0  # nothing connects before Connect

        connect(tab, "127.0.0.1", str(server.port))
        wait_for(proxy, lambda: tab.badge.text() == "CONNECTED", "CONNECTED in the tab")
        assert server.opened == 1
        assert tab.test_button.isEnabled()

        tab.test_button.click()
        wait_for(proxy, lambda: len(server.shots()) == 1, "the test shot at the server")
        shot = server.shots()[0]["shot"]
        assert shot["ballSpeed"] == 150.0 and shot["verticalLaunchAngle"] == 12.5
        assert shot["spinSpeed"] == 2500.0
        wait_for(proxy, lambda: tab.last_shot.text().startswith("Test shot: 150.0 mph"), "shown")
        assert tab.notice.text() == "Test shot sent. OpenGolfSim: shot echoed."

        tab.connect_button.click()  # Disconnect
        wait_for(proxy, lambda: server.closed == 1, "the connection closed at the server")
        wait_for(proxy, lambda: tab.badge.text() == "OFF", "OFF in the tab")
        assert not tab.test_button.isEnabled()
        assert server.opened == 1
    finally:
        if proxy.state == "running":
            window.send_stop()
            proxy.end_session()
        proxy.wait_worker(60.0)
        proxy.drain()
        window.close_after_end = False
        window.close()
        qapp().removeEventFilter(window)
        window.deleteLater()
        process_events()
        server.close()
