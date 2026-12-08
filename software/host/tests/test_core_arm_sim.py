"""The arm manager with its threads, the simulated controller (protocol 2: ready, ready auto,
ready bench, stop, state, fault) and the test cameras (synthetic balls: real shots).

These tests use ``arm_sim_setup``: arm commands are permitted, and each test checks the
lines that the simulator received.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from integration_rig import Events, session_folder, start_app
from test_core_safety import is_arm_command

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp
from flopshot.runner.simulate import SimSetup
from flopshot.storage.reader import read_session


def sent(s: SimSetup) -> list[str]:
    """The commands that the simulator received, without the request numbers."""
    lines = list(s.server.controller.lines_received)
    return [line.split(" ", 1)[1] if line.startswith("@") else line for line in lines]


def arm_lines(s: SimSetup) -> list[str]:
    return [line for line in sent(s) if is_arm_command(line)]


def wait_for(pred: Any, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return
        time.sleep(0.02)
    raise AssertionError("the condition did not occur")


def arm_state(events: Events, state: str, n: int = 1) -> out.ArmState:
    return events.wait(out.ArmState, n, pred=lambda e: e.state == state)[-1]


def push_ready(app: CaptureApp) -> None:
    """The R key: UserActivity, then Ready (the contract of the UI)."""
    app.command(cmd.UserActivity())
    app.command(cmd.Ready())


def shot(s: SimSetup, events: Events, n: int) -> out.RecordCompleted:
    assert s.server.controller.inject_shot("radar")
    return events.wait(out.RecordCompleted, n, pred=lambda e: e.kind == "shot")[-1]


def test_arm_extend_auto_stop_and_end(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        time.sleep(0.3)
        assert arm_lines(s) == [] and not ctl.armed  # no arm at the session start
        push_ready(app)
        state = arm_state(events, "armed")
        assert ctl.armed and ctl.mode == "normal"
        assert state.arm_end_ns is not None and state.auto_end_ns is not None
        assert arm_lines(s) == ["ready 300"]
        push_ready(app)  # R while armed: one user extension
        wait_for(lambda: len(arm_lines(s)) == 2)
        app.command(cmd.UserActivity())  # another key: no extension (owner decision 1)
        time.sleep(0.3)
        assert arm_lines(s) == ["ready 300"] * 2
        rec = shot(s, events, 1)
        names = {r["name"]: r["pass"] for r in rec.checks["results"]}
        assert names["ball_seen_a"] and names["ball_seen_b"]
        wait_for(lambda: arm_lines(s)[-1] == "ready auto 300")
        app.command(cmd.UserActivity())
        app.command(cmd.Stop())
        arm_state(events, "idle", 2)
        wait_for(lambda: not ctl.armed)
        assert sent(s)[-1] == "stop"
        first = events.of(out.SessionCountsEvent)[0]
        assert (first.attempts, first.ball_images_in_a_row, first.missed) == (0, 0, 0)
        counts = events.wait(out.SessionCountsEvent, 2)[-1]
        assert counts.attempts == 1 and counts.ball_images_in_a_row == 1
        assert counts.attempts_in_window == 1
    finally:
        app.end()
    assert sent(s)[-1] == "stop"
    data = json.loads((session_folder(tmp_path) / "session.json").read_text("utf-8"))
    assert data["settings"]["arm_time_s"] == 300


def test_auto_extension_refused_after_auto_limit(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        app.command(cmd.ChangeSetting("auto_limit_s", 2))
        answer = events.wait(out.ControllerSettings)[-1]
        assert answer.values["auto_limit_s"] == 2
        app.command(cmd.SetArmTime(30))
        push_ready(app)
        state = arm_state(events, "armed")
        assert state.auto_end_ns is not None
        assert state.auto_end_ns - state.arm_end_ns < 0  # 2 s limit, 30 s arm
        time.sleep(1.3)  # less than 1 s remains to auto_limit_s after the last key
        shot(s, events, 1)
        wait_for(lambda: arm_lines(s)[-1] == "ready auto 30")
        events.wait(out.Message, pred=lambda m: "Automatic extension refused" in m.text)
        assert ctl.armed  # the refusal does not change the arm
    finally:
        app.end()
    assert sent(s)[-1] == "stop"


def test_fault_one_stop_window_and_acknowledge(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        push_ready(app)
        arm_state(events, "armed")
        before = len(sent(s))
        ctl.inject_fault()  # a fault record, then a state record with fault true
        (raised,) = events.wait(out.FaultRaised)
        assert raised.power_off and "Disconnect the power supply" in raised.text
        arm_state(events, "fault")
        wait_for(lambda: "stop" in sent(s)[before:])
        time.sleep(0.3)
        assert sent(s)[before:].count("stop") == 1
        assert len(events.of(out.FaultRaised)) == 1
        push_ready(app)
        events.wait(out.Message, pred=lambda m: "fault window" in m.text)
        assert arm_lines(s) == ["ready 300"] and not ctl.armed
        app.command(cmd.AcknowledgeFault())
        events.wait(out.FaultCleared)
        push_ready(app)
        wait_for(lambda: ctl.armed)
        assert arm_lines(s) == ["ready 300", "ready 300"]
    finally:
        app.end()
    assert sent(s)[-1] == "stop" and not ctl.armed


def test_preview_stream_mode_no_arm_and_accessors(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        assert app.latest_frame("c") is None  # type: ignore[arg-type]
        assert app.camera_settings("c") == {}  # type: ignore[arg-type]
        push_ready(app)
        arm_state(events, "armed")
        app.command(cmd.SetPreview(True))
        wait_for(lambda: not ctl.armed)
        for camera in ("a", "b"):
            events.wait(
                out.CameraStatus, pred=lambda e, c=camera: e.camera == c and e.mode == "stream"
            )
        wait_for(lambda: app.latest_frame("a") is not None and app.latest_frame("b") is not None)
        frame = app.latest_frame("a")
        assert frame is not None and frame.camera == "a"
        assert app.camera_settings("a")["mode"] == "stream"
        push_ready(app)
        state = arm_state(events, "idle")
        assert "preview" in state.reason and not state.can_arm
        time.sleep(0.2)
        assert arm_lines(s) == ["ready 300"]
        app.command(cmd.SetPreview(False))
        for camera in ("a", "b"):
            events.wait(
                out.CameraStatus, pred=lambda e, c=camera: e.camera == c and e.mode == "trigger"
            )
        events.wait(out.ArmState, pred=lambda e: e.can_arm)
        push_ready(app)
        wait_for(lambda: ctl.armed)
    finally:
        app.end()
    assert sent(s)[-1] == "stop"


def test_settings_and_camera_controls(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    s = arm_sim_setup
    app, events = start_app(tmp_path, s)
    try:
        app.command(cmd.ReadSettings())
        answer = events.wait(out.ControllerSettings)[-1]
        assert answer.ranges["flash_count"] == {"min": 1, "max": 16}
        app.command(cmd.ChangeSetting("flash_count", 4))
        answer = events.wait(out.ControllerSettings, 2)[-1]
        assert (
            answer.values["flash_count"] == 4 and s.server.controller.settings["flash_count"] == 4
        )
        app.command(cmd.ChangeSetting("flash_count", 99))
        events.wait(out.Message, pred=lambda m: m.level == "error" and "Refused" in m.text)
        app.command(cmd.SetCameraControls("a", {"exposure": -6.0}))
        events.wait(out.CameraStatus, pred=lambda e: e.camera == "a" and "controls" in e.text)
        assert app.camera_settings("a")["exposure"] == -6.0
    finally:
        app.end()
    data = read_session(session_folder(tmp_path))
    assert data.info.camera_settings["a"]["exposure"] == -6.0
    changes = [(e["target"], e["name"], e["new"]) for e in data.events if e["type"] == "settings"]
    assert ("controller", "flash_count", 4) in changes and ("camera_a", "exposure", -6.0) in changes
    assert arm_lines(s) == []


def test_link_lost_while_armed(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        push_ready(app)
        armed = arm_state(events, "armed")
        s.server.disconnect()
        events.wait(out.LinkStatus, pred=lambda e: not e.connected)
        state = events.wait(out.ArmState, pred=lambda e: "link is lost" in e.text)[-1]
        assert state.armed and state.arm_end_ns == armed.arm_end_ns and not state.can_arm
        assert ctl.armed  # the firmware stays armed until the end of its arm time
        events.wait(out.LinkStatus, 2, pred=lambda e: e.ready)  # connects again (0.2 s)
    finally:
        app.end()
    assert sent(s)[-1] == "stop" and not ctl.armed


def test_runner_never_arms(tmp_path: Path) -> None:
    """flopshot-record --sim: the simulator arms itself (test_ready) and real shots pass. The
    app shows the arm but never sends an arm command (link.log)."""
    from test_runner import NoKeys

    from flopshot.runner import cli

    code = cli.main(
        ["--sim", "--every", "0.4", "--seconds", "2.5", "--data-root", str(tmp_path)],
        keys=NoKeys(),
    )
    assert code == 0
    folder = session_folder(tmp_path)
    data = read_session(folder)
    assert data.info.counts.passed >= 1
    log_lines = (folder / "link.log").read_text("utf-8").splitlines()
    sent_lines = [line.split("\t")[2] for line in log_lines if line.split("\t")[1] == ">"]
    assert any(line.endswith(" stop") for line in sent_lines)
    assert [line for line in sent_lines if is_arm_command(line)] == []


def test_ready_then_preview_open_at_once_does_not_arm(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    """core-arm F1 (simulator, threads): Ready, then the setup preview opens at once. The
    arm is dropped or checked at the send; if it went out, the stop follows it."""
    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        time.sleep(0.3)
        push_ready(app)
        app.command(cmd.SetPreview(True))
        wait_for(lambda: "stop" in sent(s))
        time.sleep(1.0)
        assert not ctl.armed
        assert arm_lines(s) in ([], ["ready 300"])
        if arm_lines(s):
            assert sent(s).index("stop") > sent(s).index("ready 300")
        assert not events.of(out.ArmState)[-1].armed
    finally:
        app.end()
    assert sent(s)[-1] == "stop" and not ctl.armed
