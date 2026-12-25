"""Issue #426, the joined parts: the capture core with its threads, the real link client and
the simulated controller with the fault "silent" (the socket stays open, no line comes).

The link times are short. With the default times of the app the same sequence takes
approximately 9 s to 20 s (see ``test_link_silent.py`` for the rules of the client).
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from integration_rig import Events
from test_core_arm_sim import arm_lines, arm_state, push_ready, sent

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.config import CoreConfig
from flopshot.core.core import NO_ANSWER_TEXT, RECONNECT_ARMED_TEXT, RECONNECT_TEXT
from flopshot.link.client import SILENT_AFTER
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import SimSetup, make_sim_setup

#: Short times of the link client. One failed clock measurement: 8 tries of approximately 0.1 s.
LINK = {
    "reconnect_s": 0.2,
    "clock_interval_s": 0.3,
    "timeout_margin_s": 0.05,
    "hello_timeout_s": 0.2,
}


def start(tmp_path: Path, s: SimSetup) -> tuple[CaptureApp, Events]:
    """As ``integration_rig.start_app``, with the short link times."""
    events = Events()
    app = CaptureApp(
        SessionParams(
            "integration", tmp_path, players=["Jordan"], club="7i", ball="normal", player="Jordan"
        ),
        TcpTransport("127.0.0.1", s.server.port),
        s.cameras,  # type: ignore[arg-type]
        config=CoreConfig(),
        listeners=[events],
        link_options=LINK,
    )
    app.start()
    events.wait(out.LinkStatus, pred=lambda e: e.ready)
    events.wait(out.ArmState, pred=lambda e: e.state != "stopped" and not e.unconfirmed)
    events.wait(out.CameraStatus, 2, pred=lambda e: e.connected)
    return app, events


def ready_count(events: Events) -> int:
    return len(events.of(out.LinkStatus, pred=lambda e: e.ready))


def warnings(events: Events, text: str) -> list[out.Message]:
    return events.of(out.Message, pred=lambda e: e.level == "warning" and e.text == text)


def test_the_default_number_of_failed_measurements_is_the_decision_of_the_owner() -> None:
    assert SILENT_AFTER == 2


def test_a_silent_controller_is_found_and_the_link_comes_back(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    s = sim_setup
    app, events = start(tmp_path, s)
    try:
        connections = s.server.connections
        s.server.faults.silent = True
        status = events.wait(out.LinkStatus, pred=lambda e: e.no_answer)[-1]
        assert not status.connected and not status.ready
        assert status.text.startswith(NO_ANSWER_TEXT)
        assert not app.link.wait_ready(0)
        # The controller stays silent: the client opens the port again and again (rule B),
        # and the core shows one status and one warning for the silent period.
        deadline = time.monotonic() + 10
        while s.server.connections < connections + 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert s.server.connections >= connections + 2
        assert len(events.of(out.LinkStatus, pred=lambda e: e.no_answer)) == 1
        assert len(warnings(events, NO_ANSWER_TEXT)) == 1
        last = events.of(out.LinkStatus)[-1]
        assert last.no_answer and not last.ready  # no "Port ... is open." over it
        # The user asks for a connection: permitted, and the status stays "no answer".
        app.command(cmd.Reconnect("controller"))
        # The controller answers again.
        before = ready_count(events)
        s.server.faults.silent = False
        events.wait(out.LinkStatus, before + 1, pred=lambda e: e.ready)
        assert app.link.wait_ready(0) and app.link.relation is not None
        assert not warnings(events, RECONNECT_ARMED_TEXT)
        # A second silent period gives a new status and a new warning.
        s.server.faults.silent = True
        events.wait(out.LinkStatus, 2, pred=lambda e: e.no_answer)
        events.wait(out.Message, 2, pred=lambda e: e.text == NO_ANSWER_TEXT)
        s.server.faults.silent = False
        events.wait(out.LinkStatus, before + 2, pred=lambda e: e.ready)
    finally:
        s.server.faults.silent = False
        app.end()


def test_silent_while_armed_keeps_the_rules_of_a_lost_link(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    """The same sequence as ``test_link_lost_while_armed`` (test_core_arm_sim.py)."""
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start(tmp_path, s)
    try:
        push_ready(app)
        armed = arm_state(events, "armed")
        before = ready_count(events)
        # The manual reconnect with a ready link and an arm: refused, the port stays open.
        connections = s.server.connections
        app.command(cmd.Reconnect("controller"))
        events.wait(out.Message, pred=lambda e: e.text == RECONNECT_ARMED_TEXT)
        assert s.server.connections == connections and app.link.wait_ready(0)
        s.server.faults.silent = True
        events.wait(out.LinkStatus, pred=lambda e: e.no_answer)
        state = events.wait(out.ArmState, pred=lambda e: "link is lost" in e.text)[-1]
        assert state.armed and state.arm_end_ns == armed.arm_end_ns and not state.can_arm
        assert ctl.armed  # the controller stays armed until the end of its arm time
        s.server.faults.silent = False
        events.wait(out.LinkStatus, before + 1, pred=lambda e: e.ready)
    finally:
        s.server.faults.silent = False
        app.end()
    # With the short clock interval, a clock request can follow the stop of the session end.
    assert [line for line in sent(s) if line != "clock"][-1] == "stop" and not ctl.armed


def test_reconnect_on_request_with_a_ready_link_and_no_arm(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    s = sim_setup
    app, events = start(tmp_path, s)
    try:
        connections, before = s.server.connections, ready_count(events)
        app.command(cmd.Reconnect("controller"))
        events.wait(out.Message, pred=lambda e: e.text == RECONNECT_TEXT)
        events.wait(out.LinkStatus, before + 1, pred=lambda e: e.ready)
        assert s.server.connections == connections + 1
        assert not events.of(out.LinkStatus, pred=lambda e: e.no_answer)
        assert not events.of(
            out.Message, pred=lambda e: e.level == "warning" and e.source == "link"
        )
    finally:
        app.end()


@pytest.mark.parametrize(("proto", "command"), [(2, cmd.Ready()), (4, cmd.BenchArm(30, True))])
def test_an_arm_command_directly_after_the_reconnect_does_not_arm(
    tmp_path: Path, proto: int, command: cmd.Command
) -> None:
    """The review of issue #426, Core 1: the port must not close while the strobe is armed.
    Before the correction, the strobe was armed at the close in 30 of 30 tries."""
    s = make_sim_setup(seed=3, proto=proto)
    try:
        app, events = start(tmp_path, s)
        armed_at_close: list[bool] = []
        close = app.link.transport.close

        def watched_close() -> None:
            armed_at_close.append(s.server.controller.armed)
            close()

        app.link.transport.close = watched_close  # type: ignore[method-assign]
        try:
            for _ in range(30):
                before, closes = ready_count(events), len(armed_at_close)
                app.command(cmd.Reconnect("controller"))
                app.command(command)
                events.wait(out.LinkStatus, before + 1, pred=lambda e: e.ready)
                assert len(armed_at_close) > closes
            assert armed_at_close.count(True) == 0 and arm_lines(s) == []
            app.command(command)  # the link is ready: now it arms
            events.wait(out.ArmState, pred=lambda e: e.armed)
            assert len(arm_lines(s)) == 1
        finally:
            app.end()
    finally:
        s.close()


def test_the_take_back_of_the_port_opens_it_one_time(tmp_path: Path, sim_setup: SimSetup) -> None:
    """The review of issue #426, Link 4: the end of the firmware update must not close the
    connection that ``resume_port()`` opens. The controller is silent here, thus the new
    connection is open and not ready, and the test waits for it in ``resume_port()``."""
    s = sim_setup
    app, events = start(tmp_path, s)
    try:
        app.command(cmd.ReleaseController(True))
        events.wait(out.ControllerReleased, pred=lambda e: e.released and e.ok)
        resume = app.core._resume_link
        assert resume is not None

        def resume_and_wait() -> None:
            resume()
            deadline = time.monotonic() + 5
            while not app.link.connected and time.monotonic() < deadline:
                time.sleep(0.001)

        app.core._resume_link = resume_and_wait
        connections, before = s.server.connections, ready_count(events)
        s.server.faults.silent = True
        app.command(cmd.ReleaseController(False))
        events.wait(out.ControllerReleased, 2)
        time.sleep(0.3)  # three steps of the reader; the client itself closes after 1 s
        assert s.server.connections == connections + 1
        assert not events.of(out.LinkStatus, pred=lambda e: e.asked)
        s.server.faults.silent = False
        events.wait(out.LinkStatus, before + 1, pred=lambda e: e.ready)
    finally:
        s.server.faults.silent = False
        app.end()
