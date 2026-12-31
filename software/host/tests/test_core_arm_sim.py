"""The arm manager with its threads, the simulated controller (ready, ready extend, ready auto,
ready bench, stop, state, fault) and the test cameras (synthetic balls: real shots).

These tests use ``arm_sim_setup``: arm commands are permitted, and each test checks the
lines that the simulator received.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from integration_rig import Events, session_folder, start_app
from tee_fake import FakeTeeWatcher
from test_core_safety import is_arm_command

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp
from flopshot.link.linklog import RECEIVED, SENT, read_link_log
from flopshot.runner.simulate import TEE_BALL, SimSetup, make_sim_setup
from flopshot.sim.controller import REASON_STOP_SHOT
from flopshot.sim.output import SimFaults
from flopshot.storage.reader import read_session, read_shot
from flopshot.teewatch.types import TeeWatchConfig, TeeZone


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
        # The UserActivity before Ready: its 'ready extend' goes first, or Ready drops it.
        wait_for(lambda: arm_lines(s).count("ready 300") == 2)
        n = len(arm_lines(s))
        assert set(arm_lines(s)) <= {"ready 300", "ready extend 300"}
        app.command(cmd.UserActivity())  # another key: the extend-only command (issue #50)
        wait_for(lambda: len(arm_lines(s)) == n + 1)
        time.sleep(0.3)
        assert arm_lines(s)[n:] == ["ready extend 300"]  # one, and no plain 'ready'
        assert ctl.armed and ctl.mode == "normal"
        rec = shot(s, events, 1)
        names = {r["name"]: r["pass"] for r in rec.checks["results"]}
        assert names["ball_seen_a"] and names["ball_seen_b"]
        wait_for(lambda: arm_lines(s)[-1] == "ready auto 300")
        app.command(cmd.UserActivity())
        app.command(cmd.Stop())
        arm_state(events, "idle", 2)
        wait_for(lambda: not ctl.armed)
        assert sent(s)[-1] == "stop"
        assert arm_lines(s).count("ready 300") == 2  # only from the two pushes of R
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
        app.command(cmd.SetCameraControls("a", {"exposure": -5.0}))
        events.wait(out.CameraStatus, pred=lambda e: e.camera == "a" and "controls" in e.text)
        assert app.camera_settings("a")["exposure"] == -5.0
    finally:
        app.end()
    data = read_session(session_folder(tmp_path))
    assert data.info.camera_settings["a"]["exposure"] == -5.0
    changes = [(e["target"], e["name"], e["new"]) for e in data.events if e["type"] == "settings"]
    assert ("controller", "flash_count", 4) in changes and ("camera_a", "exposure", -5.0) in changes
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


def _stop_wire_slice(log_path: Path) -> tuple[int, list[dict[str, Any]]]:
    """The received records between the first ``stop`` after ``ready`` and the second ``ready``."""
    entries = list(read_link_log(log_path))
    first_ready = next(
        i
        for i, e in enumerate(entries)
        if e.direction == SENT and e.line.split(" ", 1)[-1] == "ready 300"
    )
    stop_idx = next(
        i
        for i, e in enumerate(entries[first_ready + 1 :], start=first_ready + 1)
        if e.direction == SENT and e.line.split(" ", 1)[-1] == "stop"
    )
    stop_req = int(entries[stop_idx].line.split(" ", 1)[0][1:])
    next_ready = next(
        (
            i
            for i, e in enumerate(entries[stop_idx + 1 :], start=stop_idx + 1)
            if e.direction == SENT and e.line.split(" ", 1)[-1] == "ready 300"
        ),
        len(entries),
    )
    records = [
        json.loads(e.line[1:])
        for e in entries[stop_idx + 1 : next_ready]
        if e.direction == RECEIVED and e.line.startswith("@")
    ]
    return stop_req, records


def _stop_after_trigger(s: SimSetup, app: CaptureApp, delay_us: int) -> None:
    """Trigger ``cmd.Stop()`` once on the first shot, ``delay_us`` after its camera trigger."""
    ctl = s.server.controller
    inner_hook = ctl.on_camera_trigger
    assert inner_hook is not None
    armed_hook = [True]

    def on_trigger(camera_us: int) -> None:
        inner_hook(camera_us)
        if not armed_hook[0]:
            return
        armed_hook[0] = False

        def send_stop() -> None:
            while ctl.clock.now_us() < camera_us + delay_us:
                time.sleep(0.001)
            app.command(cmd.Stop())

        threading.Thread(target=send_stop, daemon=True).start()

    ctl.on_camera_trigger = on_trigger


@pytest.mark.parametrize("stop_shot_before_ack", [False, True])
@pytest.mark.parametrize("phase", ["collection", "flash_sequence"])
def test_stop_during_shot_two_orders(
    tmp_path: Path, stop_shot_before_ack: bool, phase: str
) -> None:
    """CaptureApp + Core + ArmManager handle both orders of stop ack and shot lines,
    during data collection and during the flash sequence."""
    s = make_sim_setup(seed=13, stop_shot_before_ack=stop_shot_before_ack)
    ctl = s.server.controller
    ctl.settings["lockout_ms"] = 100
    # The times of the phases are for ball flashes at the trigger, with no prediction.
    ctl.settings.update(club_auto=0, impact_margin_us=0, mic_wait_ms=50)
    try:
        ctl.settings["club_flash_count"] = 0  # also a default until 0.14.0
        app, events = start_app(tmp_path, s)
        try:
            app.command(cmd.ChangeSetting("radar_post_ms", 800))
            settings_count = 1
            if phase == "flash_sequence":
                app.command(cmd.ChangeSetting("flash_period_us", 25_000))
                settings_count = 2
            events.wait(out.ControllerSettings, settings_count)

            push_ready(app)
            arm_state(events, "armed")
            after_arm = len(sent(s))

            delay_us = 10_000 if phase == "flash_sequence" else 40_000
            _stop_after_trigger(s, app, delay_us)
            assert ctl.inject_shot("radar")

            (rec1,) = events.wait(out.RecordCompleted, 1, timeout=15.0)
            assert rec1.kind == "shot"
            events.wait(
                out.Message,
                pred=lambda m: m.source == "controller" and m.text == "'stop' done",
            )
            wait_for(
                lambda: (
                    not ctl.armed
                    and ctl.seq == "idle"
                    and events.of(out.ArmState)[-1].state == "idle"
                    and not events.of(out.ArmState)[-1].armed
                    and not events.of(out.ArmState)[-1].unconfirmed
                )
            )
            assert (ctl._console_until_us is not None) is (phase == "flash_sequence")
            # No second stop sent to the controller.
            cmds = [c for c in sent(s)[after_arm:] if c != "clock"]
            assert cmds == ["stop"]
            assert [
                m
                for m in events.of(out.Message)
                if m.level in ("warning", "error") and m.source != "calibration"
            ] == []

            # The next arm works and the subsequent shot records normally.
            n_armed = len(events.of(out.ArmState, lambda e: e.state == "armed"))
            push_ready(app)
            armed2 = events.wait(out.ArmState, n_armed + 1, pred=lambda e: e.state == "armed")[-1]
            assert armed2.armed and not armed2.unconfirmed and ctl.armed
            rec2 = shot(s, events, 2)
            assert rec2.verdict == "pass", rec2.failed
            assert [
                m
                for m in events.of(out.Message)
                if m.level in ("warning", "error") and m.source != "calibration"
            ] == []
        finally:
            app.end()
        assert app.end_errors == []
    finally:
        s.close()

    folder = session_folder(tmp_path)
    data = read_session(folder)
    assert len(data.records) == 2
    p1, p2 = data.records[0].path, data.records[1].path
    r1 = read_shot(p1, load_images=True)
    r2 = read_shot(p2, load_images=True)

    head1 = json.loads((p1 / "link.txt").read_text("utf-8").splitlines()[0][1:])
    assert head1["flags"]["aborted"] is True
    assert len(head1["flash_us"]) == 8
    assert head1["flash_error"] is None
    if phase == "flash_sequence":
        assert head1["shutter_a"]["close_us"] is None
    else:
        assert head1["shutter_a"]["close_us"] is not None
    assert r1.radar.missing is not None and r1.radar.missing > 0
    for c_id in ("a", "b"):
        assert r1.cameras[c_id].status == "ok"
        assert r1.cameras[c_id].frames[0].image.shape == (800, 1280)

    head2 = json.loads((p2 / "link.txt").read_text("utf-8").splitlines()[0][1:])
    assert head2["flags"]["aborted"] is False
    assert len(head2["flash_us"]) == 8
    assert r2.checks["verdict"] == "pass"
    assert r2.radar.status == "ok" and r2.radar.missing == 0
    for c_id in ("a", "b"):
        assert r2.cameras[c_id].status == "ok"
        assert r2.cameras[c_id].frames[0].image.shape == (800, 1280)

    stop_req, wire = _stop_wire_slice(folder / "link.log")
    idx_ack = next(
        i
        for i, r in enumerate(wire)
        if r["t"] == "ack" and r["cmd"] == "stop" and r["req"] == stop_req
    )
    idx_shot = next(i for i, r in enumerate(wire) if r["t"] == "shot" and r["id"] == 1)
    idx_end = next(i for i, r in enumerate(wire) if r["t"] == "shot_end" and r["id"] == 1)
    idx_idle = next(
        i
        for i, r in enumerate(wire)
        if r["t"] == "state" and r["state"] == "idle" and r["reason"] == REASON_STOP_SHOT
    )
    assert idx_shot < idx_end < idx_idle
    if stop_shot_before_ack:
        assert idx_idle < idx_ack
    else:
        assert idx_ack < idx_shot


def test_ready_when_idle_arrives_before_stop_ack(tmp_path: Path) -> None:
    """When ``state idle`` arrives before a delayed ``stop`` ack and the user pushes Ready
    immediately, ``ArmManager`` waits for the stop ack, sends no second stop, emits no warning,
    and arms cleanly."""
    s = make_sim_setup(
        seed=19,
        stop_shot_before_ack=True,
        faults=SimFaults(ack_delay_s={"stop": 0.1}),
    )
    ctl = s.server.controller
    ctl.settings["lockout_ms"] = 100
    try:
        app, events = start_app(tmp_path, s)
        try:
            app.command(cmd.ChangeSetting("radar_post_ms", 600))
            events.wait(out.ControllerSettings, 1)

            push_ready(app)
            arm_state(events, "armed")
            after_arm = len(sent(s))
            n_idle = len(events.of(out.ArmState, lambda e: e.state == "idle"))

            _stop_after_trigger(s, app, 40_000)
            assert ctl.inject_shot("radar")

            # Wait for the new idle state (before the delayed stop ack arrives).
            arm_state(events, "idle", n_idle + 1)
            n_armed = len(events.of(out.ArmState, lambda e: e.state == "armed"))
            push_ready(app)

            armed2 = events.wait(
                out.ArmState, n_armed + 1, pred=lambda e: e.state == "armed", timeout=10.0
            )[-1]
            assert armed2.armed and not armed2.unconfirmed and ctl.armed
            cmds = [c for c in sent(s)[after_arm:] if c not in ("get", "clock")]
            assert cmds == ["stop", "ready 300"]

            rec2 = shot(s, events, 2)
            assert rec2.verdict == "pass", rec2.failed
            assert [
                m
                for m in events.of(out.Message)
                if m.level in ("warning", "error") and m.source != "calibration"
            ] == []
        finally:
            app.end()
        assert app.end_errors == []
    finally:
        s.close()

    folder = session_folder(tmp_path)
    data = read_session(folder)
    assert len(data.records) == 2
    stop_req, wire = _stop_wire_slice(folder / "link.log")
    idx_shot = next(i for i, r in enumerate(wire) if r["t"] == "shot" and r["id"] == 1)
    idx_end = next(i for i, r in enumerate(wire) if r["t"] == "shot_end" and r["id"] == 1)
    idx_idle = next(
        i
        for i, r in enumerate(wire)
        if r["t"] == "state" and r["state"] == "idle" and r["reason"] == REASON_STOP_SHOT
    )
    idx_ack = next(
        i
        for i, r in enumerate(wire)
        if r["t"] == "ack" and r["cmd"] == "stop" and r["req"] == stop_req
    )
    assert idx_shot < idx_end < idx_idle < idx_ack


@pytest.mark.parametrize("stop_shot_before_ack", [False, True])
def test_stop_during_gated_shot_two_orders(tmp_path: Path, stop_shot_before_ack: bool) -> None:
    """CaptureApp + SimServer with ``ball_gate=1`` and ``FakeTeeWatcher`` preserve
    ``ShotRecord.tee`` in both orders of stop ack and shot lines, confirm the stop without a
    second ``stop`` or warnings, and arm cleanly for the next shot."""
    s = make_sim_setup(
        seed=17,
        tee_scene=True,
        proto=3,
        stop_shot_before_ack=stop_shot_before_ack,
    )
    ctl = s.server.controller
    ctl.settings["lockout_ms"] = 100
    zones = {c: TeeZone(x, y, 60.0) for c, (x, y) in TEE_BALL.items()}
    tee_config = TeeWatchConfig(zones=zones)  # type: ignore[arg-type]
    try:
        app, events = start_app(tmp_path, s, tee_factory=FakeTeeWatcher)
        try:
            app.command(cmd.ChangeSetting("radar_post_ms", 800))
            events.wait(out.ControllerSettings, 1)
            app.command(cmd.SetTeeWatch(True, tee_config))
            events.wait(out.TeeEvent, pred=lambda e: e.enabled)

            push_ready(app)
            arm_state(events, "armed")
            events.wait(out.TeeEvent, pred=lambda e: e.gate == "open", timeout=10.0)
            events.wait(
                out.Message,
                pred=lambda m: m.source == "tee" and "Ball gate open" in m.text,
            )
            wait_for(lambda: ctl.gate_open and not ctl.watch_on)
            after_open = len(sent(s))

            _stop_after_trigger(s, app, 40_000)
            assert ctl.inject_shot("radar")

            (rec1,) = events.wait(out.RecordCompleted, 1, timeout=15.0)
            assert rec1.kind == "shot"
            events.wait(
                out.Message,
                pred=lambda m: m.source == "controller" and m.text == "'stop' done",
            )
            wait_for(
                lambda: (
                    not ctl.armed
                    and ctl.seq == "idle"
                    and events.of(out.ArmState)[-1].state == "idle"
                    and not events.of(out.ArmState)[-1].armed
                    and not events.of(out.ArmState)[-1].unconfirmed
                )
            )
            cmds = [c for c in sent(s)[after_open:] if c != "clock"]
            assert cmds == ["stop"]
            assert [
                m
                for m in events.of(out.Message)
                if m.level in ("warning", "error") and m.source != "calibration"
            ] == []

            # The next arm works, opens the ball gate, and records the next shot normally.
            n_armed = len(events.of(out.ArmState, lambda e: e.state == "armed"))
            n_open = len(events.of(out.TeeEvent, lambda e: e.gate == "open"))
            push_ready(app)
            armed2 = events.wait(out.ArmState, n_armed + 1, pred=lambda e: e.state == "armed")[-1]
            assert armed2.armed and not armed2.unconfirmed and ctl.armed
            events.wait(out.TeeEvent, n_open + 1, pred=lambda e: e.gate == "open", timeout=10.0)
            events.wait(
                out.Message,
                2,
                pred=lambda m: m.source == "tee" and "Ball gate open" in m.text,
            )
            rec2 = shot(s, events, 2)
            assert rec2.verdict == "pass", rec2.failed
            assert [
                m
                for m in events.of(out.Message)
                if m.level in ("warning", "error") and m.source != "calibration"
            ] == []
        finally:
            app.end()
        assert app.end_errors == []
    finally:
        s.close()

    folder = session_folder(tmp_path)
    data = read_session(folder)
    assert len(data.records) == 2
    assert data.orphans == []
    r1 = read_shot(data.records[0].path, load_images=True)
    r2 = read_shot(data.records[1].path, load_images=True)

    head1 = json.loads((data.records[0].path / "link.txt").read_text("utf-8").splitlines()[0][1:])
    assert head1["flags"]["aborted"] is True
    assert head1["gate"] == "open"
    assert r1.tee is not None
    assert r1.tee.gate == "open" and r1.tee.lit is True and r1.tee.gone is None
    assert r1.tee.still_s is not None and r1.tee.still_s >= 1.0
    assert r1.tee.ready_dx_mm == 0.0 and r1.tee.ready_dy_mm == 0.0
    for c_id in ("a", "b"):
        assert r1.cameras[c_id].status == "ok"
        assert len(r1.cameras[c_id].frames) == 1

    assert r2.tee is not None
    assert r2.tee.gate == "open" and r2.tee.lit is True
    assert r2.tee.still_s is not None and r2.tee.still_s >= 1.0
    assert r2.checks["verdict"] == "pass"

    stop_req, wire = _stop_wire_slice(folder / "link.log")
    idx_ack = next(
        i
        for i, r in enumerate(wire)
        if r["t"] == "ack" and r["cmd"] == "stop" and r["req"] == stop_req
    )
    idx_shot = next(i for i, r in enumerate(wire) if r["t"] == "shot" and r["id"] == 1)
    idx_end = next(i for i, r in enumerate(wire) if r["t"] == "shot_end" and r["id"] == 1)
    idx_idle = next(
        i
        for i, r in enumerate(wire)
        if r["t"] == "state" and r["state"] == "idle" and r["reason"] == REASON_STOP_SHOT
    )
    assert idx_shot < idx_end < idx_idle
    if stop_shot_before_ack:
        assert idx_idle < idx_ack
    else:
        assert idx_ack < idx_shot
