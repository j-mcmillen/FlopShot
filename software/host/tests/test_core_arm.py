"""The arm manager (design section 9) with the core rig: a test clock, no threads, and a fake
controller that follows the arm rules of controller link 7.4 and 7.10."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig, S, ball_image, make_hello, reply
from test_core_safety import is_arm_command

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import (
    ARM_END_GRACE_NS,
    granted_seconds,
    needs_power_off,
)
from flopshot.link.client import ControllerRestart, LinkDisconnected, LinkReady, Reply
from flopshot.link.protocol import dumps_record
from flopshot.sim.controller import DEFAULT_FAULT

REAL = ("frame_a", "frame_b", "ball_seen_a", "ball_seen_b")
CAM = 31 / 1e6  # camera_us - trigger_us of the simulated shot records

# Firmware 0.4.0 texts (shot.c, strobe.c).
FW_LOW_FAULT = (
    "FAULT: The bank voltage stayed below 12.00 V for more than 1 s (now 6.10 V).\n"
    "A failure possibly keeps the emitters on. The strobe is disarmed.\n"
    "DISCONNECT THE USB-C POWER SUPPLY (OR THE BENCH SUPPLY) NOW. KEEP AWAY FROM THE EMITTERS.\n"
    "Restart the controller before you arm again."
)
FW_HIGH_FAULT = (
    "FAULT: The bank voltage is 16.02 V, above 15.8 V. The strobe is disarmed. "
    "Disconnect the power supply and examine it."
)
FW_LATCHED = (
    "The strobe module has a fault: The bank voltage stayed low while armed: a failure "
    "possibly keeps the emitters on. Type 'status'."
)
FW_MEASURE = "The bank voltage measurement failed. The strobe is disarmed."


class Controller:
    """The arm part of the firmware (controller link 7.4, 7.10), on the rig's FakeLink.

    It sends the ``state`` record of an arm or an extension before the ack, as firmware
    0.4.0 does, unless ``lose_state`` is set.
    """

    def __init__(self, rig: Rig, auto_limit_s: int = 3600) -> None:
        self.rig = rig
        self.mode: str | None = None
        self.end_ns = 0
        self.last_user_ns = 0
        rig.link.settings["auto_limit_s"] = auto_limit_s
        self.lose_state = False
        self.stop_error: Exception | None = None
        self._fallback = rig.link.request
        rig.link.request = self.request  # type: ignore[method-assign]

    @property
    def armed(self) -> bool:
        return self.mode is not None and self.rig.clock.now_ns() < self.end_ns

    def state(self, record: dict[str, Any]) -> None:
        if not self.lose_state:
            self.rig.feed([dumps_record({"t": "state", **record})])

    def request(self, command: str, timeout: float | None = None) -> Reply:
        words = command.split()
        if words[0] == "ready":
            self.rig.link.commands.append(command)
            return self.ready(words[1:])
        if words[0] == "stop":
            if self.stop_error is not None:
                raise self.stop_error
            self.rig.link.commands.append(command)
            if self.mode is not None:
                self.mode = None
                self.state({"state": "idle", "reason": "The command 'stop' was given."})
            return reply("stop", text="Disarmed.")
        return self._fallback(command, timeout)

    def ready(self, args: list[str]) -> Reply:
        kind = args[0] if args[0] in ("auto", "bench") else "normal"
        seconds = int(args[-1])
        now = self.rig.clock.now_ns()
        if not self.armed:
            self.mode = None
            if kind == "auto":
                return reply("ready", ok=False, text="Refused: an automatic extension ...")
            self.mode = kind
            self.end_ns = now + seconds * S
            self.last_user_ns = now
            self.state({"state": "ready", "mode": kind, "seconds": seconds})
            return reply("ready", text=f"ARMED ({kind} arm) for {seconds} s. The sequencer...")
        if self.mode == "bench" or kind == "bench":
            return reply("ready", ok=False, text="Refused: a bench arm cannot be extended.")
        end = now + seconds * S
        if kind == "auto":
            cap = self.last_user_ns + int(self.rig.link.settings["auto_limit_s"]) * S
            if cap - now < S:
                return reply("ready", ok=False, text="Refused: auto_limit_s has passed.")
            end = min(end, cap)
        else:
            self.last_user_ns = now
        self.end_ns = end
        granted = -(-(end - now) // S)
        self.state({"state": "ready", "mode": "normal", "seconds": granted})
        who = "Automatic" if kind == "auto" else "User"
        return reply("ready", text=f"{who} extension: the strobe stays armed for {granted} s.")


def arm_commands(rig: Rig) -> list[str]:
    return [c for c in rig.link.commands if is_arm_command(c)]


def last_arm(rig: Rig) -> out.ArmState:
    return rig.of(out.ArmState)[-1]


def make(tmp_path: Path, auto_limit_s: int = 3600, proto: int = 2) -> tuple[Rig, Controller]:
    rig = Rig(tmp_path)
    ctl = Controller(rig, auto_limit_s)
    rig.ready(proto=proto)  # the handshake, the first get and the stop of the session start
    assert rig.link.commands == ["get", "stop"]
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("idle", False, False)
    return rig, ctl


def after_start(rig: Rig) -> list[str]:
    """The commands after the stop of the session start (design 9.1)."""
    commands = rig.link.commands
    return commands[commands.index("stop") + 1 :]


def armed_rig(tmp_path: Path, auto_limit_s: int = 3600) -> tuple[Rig, Controller]:
    rig, ctl = make(tmp_path, auto_limit_s)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert ctl.armed and last_arm(rig).state == "armed"
    return rig, ctl


def real_shot(rig: Rig, shot_id: int, t: float, balls: bool = True) -> out.RecordCompleted:
    image = ball_image() if balls else None
    rig.frame("a", t + CAM + 0.03, image=image)
    rig.frame("b", t + CAM + 0.03, image=image)
    rig.feed(rig.lines(shot_id, t), at_s=t + 0.2)
    rig.run_jobs()
    return rig.of(out.RecordCompleted)[-1]


# ====================================================================== arm and Ready


def test_no_arm_at_the_session_start(tmp_path: Path) -> None:
    rig, _ = make(tmp_path)
    rig.at(5.0)
    assert arm_commands(rig) == []
    state = last_arm(rig)
    assert (state.state, state.armed, state.can_arm, state.reason) == ("idle", False, True, "")


def test_ready_arms_with_the_arm_time(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.at(2.0)
    rig.core.handle(cmd.UserActivity())  # IDLE: the other keys do not arm
    rig.run_jobs()
    assert arm_commands(rig) == []
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    state = last_arm(rig)
    assert state.armed and state.state == "armed" and state.can_arm
    assert state.arm_end_ns == 2 * S + 300 * S
    assert state.auto_end_ns == 2 * S + 3600 * S  # last user extension + auto_limit_s


def test_only_ready_extends_and_a_queued_extension_absorbs_the_next(tmp_path: Path) -> None:
    """Firmware without the extend-only command (protocol 2 here): only R (Ready) extends a
    normal arm. Protocol 5: tests/test_core_arm_extend_only.py."""
    rig, ctl = armed_rig(tmp_path)
    rig.at(10.0)
    rig.core.handle(cmd.UserActivity())  # a key of the main window: no extension
    rig.core.handle(cmd.UserActivity())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    rig.core.handle(cmd.UserActivity())  # R: UserActivity, then Ready
    rig.core.handle(cmd.Ready())
    rig.core.handle(cmd.Ready())  # the first extension is still in the queue: absorbed
    rig.at(10.3)  # the runner sends it now: its arm time starts now
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300", "ready 300"]
    assert last_arm(rig).arm_end_ns == round(10.3 * S) + 300 * S
    assert last_arm(rig).auto_end_ns == round(10.3 * S) + 3600 * S
    rig.at(11.0)
    rig.core.handle(cmd.Ready())  # a later Ready is a new extension
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"] * 3


def test_ready_and_activity_with_a_different_arm_time(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    for bad in (9, 601, 0, True):
        rig.core.handle(cmd.SetArmTime(bad))  # type: ignore[arg-type]
    assert rig.core.arm.arm_time_s == 300
    assert len([m for m in rig.messages("warning") if "arm time" in m]) == 4
    rig.core.handle(cmd.SetArmTime(120))
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 120"]
    rig.written()
    data = json.loads((rig.session.folder / "session.json").read_text("utf-8"))
    assert data["settings"] == {"arm_time_s": 120}


@pytest.mark.parametrize("proto", [2, 3, 4])
def test_user_activity_is_a_strict_no_op_with_old_firmware(tmp_path: Path, proto: int) -> None:
    """The fallback (protocol 4 or less, no extend-only command): UserActivity changes
    nothing: no command, no end, no auto end."""
    rig, ctl = make(tmp_path, proto=proto)
    rig.core.handle(cmd.UserActivity())  # IDLE
    rig.run_jobs()
    assert arm_commands(rig) == []
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    before = last_arm(rig)
    arm = rig.core.arm
    seen = (arm.arm_end_ns, arm.last_user_ns, arm.auto_end_ns, arm.owned)
    n = len(rig.of(out.ArmState))
    for t in (20.0, 150.0, before.arm_end_ns / S - 0.5):
        rig.at(t)
        rig.core.handle(cmd.UserActivity())
        rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    assert (arm.arm_end_ns, arm.last_user_ns, arm.auto_end_ns, arm.owned) == seen
    assert len(rig.of(out.ArmState)) == n


def test_auto_extension_ack_that_shows_a_new_arm_is_stopped(tmp_path: Path) -> None:
    """The firmware refuses 'ready auto' in IDLE. If an ack shows a new arm all the same, the
    app stops it (only R arms)."""
    rig, ctl = armed_rig(tmp_path)
    inner = ctl.request

    def fresh(command: str, timeout: float | None = None) -> Reply:
        if command.startswith("ready auto"):
            rig.link.commands.append(command)
            return reply("ready", text="ARMED (normal arm) for 300 s.")
        return inner(command, timeout)

    rig.link.request = fresh  # type: ignore[method-assign]
    real_shot(rig, 1, 4.0)
    assert rig.link.commands[-2:] == ["ready auto 300", "stop"]
    assert any("Push Ready" in m for m in rig.messages("warning"))


def test_arm_ack_gives_the_end_when_the_state_record_is_lost(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    ctl.lose_state = True
    rig.at(3.0)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    state = last_arm(rig)
    assert state.armed and state.arm_end_ns == 303 * S


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("ARMED (normal arm) for 300 s. The sequencer waits for a trigger.", 300),
        ("User extension: the strobe stays armed for 41 s from now.", 41),
        ("Bench arm for 60 s. The lower limit of 13.0 V is not applicable.", 60),
        ("Refused: the sequencer is not in IDLE.", None),
    ],
)
def test_granted_seconds(text: str, seconds: int | None) -> None:
    assert granted_seconds(text) == seconds


# ====================================================================== refusals


def test_ready_is_refused_without_a_ready_link(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    Controller(rig)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == []
    assert "not connected" in last_arm(rig).reason and not last_arm(rig).can_arm
    assert any("does not arm" in m for m in rig.messages("warning"))


def test_ready_is_refused_with_protocol_1(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    Controller(rig)
    old = dataclasses.replace(make_hello(), proto=1)
    rig.core.handle(LinkReady(rig.clock.now_ns(), old, None))
    rig.run_jobs()
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == []
    assert "protocol version 1" in last_arm(rig).reason


def test_disk_below_2_gb_refuses_the_arm(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.free_gb = 1.0
    rig.core.check_disk()
    rig.run_jobs()
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == [] and "2 GB" in last_arm(rig).reason
    rig.free_gb = 50.0
    rig.core.check_disk()
    rig.run_jobs()
    assert last_arm(rig).can_arm
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]


# ====================================================================== automatic extension


def test_auto_extension_only_after_a_real_shot_while_armed(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rec = real_shot(rig, 1, 4.0)  # a real shot in IDLE (for example a trig): no extension
    assert rec.verdict is not None and arm_commands(rig) == []
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    rec = real_shot(rig, 2, 8.0)
    names = {r["name"]: r["pass"] for r in rec.checks["results"]}
    assert names["ball_seen_a"] and names["ball_seen_b"] and names["frame_a"]
    assert arm_commands(rig) == ["ready 300", "ready auto 300"]
    rec = real_shot(rig, 3, 12.0, balls=False)  # no moving ball: no extension
    assert arm_commands(rig) == ["ready 300", "ready auto 300"]
    rig.feed(rig.lines(4, 16.0), at_s=16.2)  # no frames at all
    rig.at(19.0)
    rig.run_jobs()
    assert rig.of(out.RecordCompleted)[-1].number == 4
    assert arm_commands(rig) == ["ready 300", "ready auto 300"]


def test_no_auto_extension_for_an_arm_that_the_app_did_not_start(tmp_path: Path) -> None:
    """flopshot-record --sim: the simulator arms itself (test_ready). The app never extends."""
    rig, ctl = make(tmp_path)
    rig.state_ready(seconds=10**6)
    assert last_arm(rig).armed and last_arm(rig).auto_end_ns is None
    real_shot(rig, 1, 4.0)
    rig.core.handle(cmd.UserActivity())
    rig.run_jobs()
    assert arm_commands(rig) == []


def test_auto_extension_is_refused_after_auto_limit(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path, auto_limit_s=8)  # armed at 1 s
    assert last_arm(rig).auto_end_ns == last_arm(rig).arm_end_ns - 300 * S + 8 * S
    real_shot(rig, 1, 2.0)  # 1.2 s after the arm: permitted, the end is at the limit
    assert arm_commands(rig) == ["ready 300", "ready auto 300"]
    assert last_arm(rig).arm_end_ns <= last_arm(rig).auto_end_ns + S
    real_shot(rig, 2, 8.5)  # less than 1 s to auto_limit_s after the last key: refused
    assert arm_commands(rig) == ["ready 300", "ready auto 300", "ready auto 300"]
    assert any("Automatic extension refused" in m for m in rig.messages("info"))
    assert last_arm(rig).armed


def test_no_timer_extension(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    for k in range(1, 400):
        rig.at(k * 1.0)
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    # The idle record of the arm end is lost: the app shows "idle" after the grace time.
    assert not last_arm(rig).armed and last_arm(rig).state == "idle"
    assert "arm time ended" in last_arm(rig).text


# ====================================================================== stop


def test_stop_drops_the_queued_arm_commands(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.at(10.0)
    rig.core.handle(cmd.Ready())  # an extension: queued, not sent
    rig.core.handle(cmd.Stop())
    assert last_arm(rig).state == "stopped" and last_arm(rig).armed
    assert last_arm(rig).unconfirmed
    rig.run_jobs()
    assert rig.link.commands[-1] == "stop" and arm_commands(rig) == ["ready 300"]
    state = last_arm(rig)
    assert (state.state, state.armed, state.arm_end_ns) == ("idle", False, None)
    rig.core.handle(cmd.StopController())  # the milestone 3 name: the same stop
    rig.run_jobs()
    assert after_start(rig).count("stop") == 2


def test_stop_that_fails_keeps_the_armed_state_and_the_stop_intention(tmp_path: Path) -> None:
    from flopshot.link.client import LinkNotConnected

    rig, ctl = armed_rig(tmp_path)
    end = last_arm(rig).arm_end_ns
    ctl.stop_error = LinkNotConnected("the link is not connected")
    rig.core.handle(cmd.Stop())
    rig.run_jobs()
    state = last_arm(rig)
    # The first failure: one more stop at once (the link is ready). Then the intention waits.
    assert rig.stop_jobs.tags.count("arm_stop") == 1 + 2  # 1: the stop of the session start
    assert state.armed and state.state == "stopped" and state.unconfirmed
    assert state.arm_end_ns == end
    assert any("stays armed" in m for m in rig.messages("warning"))
    ctl.stop_error = None
    rig.ready()  # the link is ready again: stop again
    assert rig.link.commands[-1] == "stop" and not ctl.armed
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("idle", False, False)


# ====================================================================== fault


@pytest.mark.parametrize(
    ("text", "power_off"),
    [
        (FW_HIGH_FAULT, True),
        (FW_LOW_FAULT, True),
        (FW_LATCHED, True),
        (DEFAULT_FAULT, True),
        (FW_MEASURE, False),
        ("FAULT: test", False),
    ],
)
def test_power_off_wording(text: str, power_off: bool) -> None:
    assert needs_power_off(text) is power_off


def test_fault_episode_one_window_one_stop_and_acknowledge(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.at(20.0)
    rig.core.handle(cmd.Ready())  # an extension, queued when the fault comes: dropped
    ctl.mode = None  # the firmware disarmed
    rig.feed([dumps_record({"t": "fault", "text": FW_HIGH_FAULT})])
    state = {"t": "state", "state": "idle", "reason": FW_HIGH_FAULT, "fault": True}
    rig.feed([dumps_record(state)])
    rig.run_jobs()
    (raised,) = rig.of(out.FaultRaised)
    assert raised.power_off and raised.text == FW_HIGH_FAULT
    assert after_start(rig).count("stop") == 1 and arm_commands(rig) == ["ready 300"]
    assert last_arm(rig).state == "fault" and not last_arm(rig).can_arm
    assert [m for m in rig.messages("error") if "FAULT" in m] == [FW_HIGH_FAULT]
    rig.core.handle(cmd.Ready())
    rig.core.handle(cmd.BenchArm(60, confirmed=True))
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    assert "fault window" in last_arm(rig).reason
    rig.core.handle(cmd.AcknowledgeFault())
    assert len(rig.of(out.FaultCleared)) == 1
    assert last_arm(rig).state == "idle" and last_arm(rig).can_arm
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300", "ready 300"]


def test_fault_reported_only_by_the_state_record(tmp_path: Path) -> None:
    """A fault record and a state record with fault true report one fault (controller link
    7.8). A stale extension record between the two reports does not start a new fault."""
    rig, ctl = armed_rig(tmp_path)
    rig.feed([dumps_record({"t": "fault", "text": FW_LOW_FAULT})])
    rig.state_ready(seconds=200)  # the state record of an extension before the fault
    rig.feed([dumps_record({"t": "state", "state": "idle", "reason": FW_LOW_FAULT, "fault": True})])
    rig.run_jobs()
    assert len(rig.of(out.FaultRaised)) == 1
    assert after_start(rig).count("stop") == 1


def test_fault_without_power_off_text_and_restart(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.feed([dumps_record({"t": "state", "state": "idle", "reason": FW_MEASURE, "fault": True})])
    rig.run_jobs()
    (raised,) = rig.of(out.FaultRaised)
    assert raised.power_off is False
    # A restart does not close the fault window: the user must close it.
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), 1234567, 9, make_hello(9), 1))
    rig.run_jobs()
    assert last_arm(rig).state == "fault" and not last_arm(rig).armed
    # A new fault after the restart is a new fault.
    rig.feed([dumps_record({"t": "fault", "text": FW_HIGH_FAULT})])
    rig.run_jobs()
    assert len(rig.of(out.FaultRaised)) == 2


# ====================================================================== preview


def test_preview_stops_and_blocks_the_arm(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(cmd.SetPreview(True))
    rig.run_jobs()
    assert rig.link.commands[-1] == "stop" and not ctl.armed
    assert rig.frames.mode_requests == [("a", "stream"), ("b", "stream")]
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    assert "preview" in last_arm(rig).reason
    rig.core.handle(cmd.SetPreview(False))
    assert rig.frames.mode_requests[-2:] == [("a", "trigger"), ("b", "trigger")]
    assert last_arm(rig).can_arm
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300", "ready 300"]


def test_preview_goes_back_to_the_session_mode(tmp_path: Path) -> None:
    rig = Rig(tmp_path, modes={"a": "stream", "b": "trigger"})
    rig.core.handle(cmd.SetPreview(True))
    rig.core.handle(cmd.SetPreview(False))
    assert rig.frames.mode_requests[-2:] == [("a", "stream"), ("b", "trigger")]


def test_the_messages_of_the_setup_pictures(tmp_path: Path) -> None:
    """Issue #639: the messages name the pictures, not the old window."""
    rig = Rig(tmp_path, modes={"a": "stream", "b": "stream"})
    told = []
    for open_ in (True, False):
        rig.core.handle(cmd.SetPreview(open_))
        told.append([m.text for m in rig.of(out.Message) if m.source == "preview"][-1])
    assert told == ["The pictures of the setup started.", "The pictures of the setup ended."]


# ====================================================================== disk


def test_disk_below_2_gb_while_armed_stops_after_the_current_record(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    image = ball_image()
    rig.frame("a", 5.0 + CAM + 0.03, image=image)
    rig.frame("b", 5.0 + CAM + 0.03, image=image)
    lines = rig.lines(1, 5.0)
    rig.feed(lines[:3], at_s=5.2)  # a shot is open
    rig.free_gb = 1.0
    rig.core.check_disk()
    rig.run_jobs()
    assert "stop" not in after_start(rig)
    assert any("after the current record" in m for m in rig.messages("warning"))
    rig.feed(lines[3:], at_s=5.3)  # the record completes (a real shot): stop, no extension
    rig.run_jobs()
    assert rig.of(out.RecordCompleted)
    assert rig.link.commands[-1] == "stop" and arm_commands(rig) == ["ready 300"]
    assert not ctl.armed and not last_arm(rig).can_arm


def test_disk_below_2_gb_while_armed_without_a_shot_stops_at_once(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.free_gb = 1.0
    rig.core.check_disk()
    rig.run_jobs()
    assert rig.link.commands[-1] == "stop" and not ctl.armed


# ====================================================================== link lost, restart


def test_link_lost_while_armed(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    end = last_arm(rig).arm_end_ns
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "gone"))
    state = last_arm(rig)
    assert state.armed and state.state == "armed" and state.arm_end_ns == end
    assert "stays armed until the end of its arm time" in state.text
    assert not state.can_arm and "not connected" in state.reason
    rig.core.handle(cmd.UserActivity())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    rig.at((end + ARM_END_GRACE_NS) / S - 0.1)
    assert last_arm(rig).armed
    rig.at((end + ARM_END_GRACE_NS) / S + 0.1)
    assert not last_arm(rig).armed and last_arm(rig).arm_end_ns is None


def test_restart_disarms_and_needs_ready(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), 1234567, 9, make_hello(9), 1))
    rig.run_jobs()
    state = last_arm(rig)
    assert not state.armed and "Push R again" in state.text
    rig.core.handle(cmd.UserActivity())
    rig.core.arm.on_record("shot", {"results": [{"name": n, "pass": True} for n in REAL]})
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]


# ====================================================================== session end


def test_session_end_sends_stop_last(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.at(10.0)
    rig.core.handle(cmd.Ready())  # an extension: queued, never sent
    rig.core.handle(cmd.EndSession())
    assert rig.link.commands[-1] == "stop"
    assert arm_commands(rig) == ["ready 300"]
    assert rig.arm_jobs.closed and rig.arm_jobs.after_close == []
    assert rig.core.arm.ended and not rig.core.armed
    rig.core.arm.ready()  # nothing after the end
    rig.core.arm.on_record("shot", {"results": []})
    assert rig.arm_jobs.queued == [] and rig.link.commands[-1] == "stop"


def test_session_end_waits_for_an_arm_command_on_its_way(tmp_path: Path) -> None:
    """A Ready on its way when the session ends: the stop comes after it on the wire."""
    import threading

    from flopshot.core.jobs import JobRunner

    rig = Rig(tmp_path)
    ctl = Controller(rig)
    rig.ready()
    gate, entered = threading.Event(), threading.Event()
    inner = rig.link.request

    def slow(command: str, timeout: float | None = None) -> Reply:
        if command.startswith("ready"):
            entered.set()
            gate.wait(2.0)
        return inner(command, timeout)

    rig.link.request = slow  # type: ignore[method-assign]
    ctl.lose_state = True  # no record from the runner thread
    runner = JobRunner(lambda done: None, "test-arm")
    rig.core.arm._jobs = runner
    rig.core.handle(cmd.Ready())
    assert entered.wait(2.0)
    threading.Timer(0.2, gate.set).start()
    rig.core.handle(cmd.EndSession())
    assert rig.link.commands[-2:] == ["ready 300", "stop"]


# ====================================================================== bench


def test_bench_arm_only_confirmed_and_never_extended(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.core.handle(cmd.BenchArm(60, confirmed=False))
    for bad in (0, 601, True):
        rig.core.handle(cmd.BenchArm(bad, confirmed=True))  # type: ignore[arg-type]
    rig.run_jobs()
    assert arm_commands(rig) == []
    rig.core.handle(cmd.BenchArm(60, confirmed=True))
    rig.run_jobs()
    assert arm_commands(rig) == ["ready bench 60"]
    state = last_arm(rig)
    assert (state.state, state.armed, state.auto_end_ns) == ("bench", True, None)
    assert not state.can_arm and "bench" in state.reason.lower()
    rig.core.handle(cmd.UserActivity())
    rig.core.handle(cmd.Ready())
    real_shot(rig, 1, 6.0)
    rig.core.handle(cmd.BenchArm(60, confirmed=True))
    rig.run_jobs()
    assert arm_commands(rig) == ["ready bench 60"]
    rig.core.handle(cmd.Stop())
    rig.run_jobs()
    assert not ctl.armed and last_arm(rig).state == "idle"


def test_bench_arm_is_refused_while_armed(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(cmd.BenchArm(60, confirmed=True))
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    assert any("Push Stop first" in m for m in rig.messages("warning"))


def test_refused_arm_shows_the_firmware_text(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.link.request = lambda c, t=None: reply(  # type: ignore[method-assign]
        "ready", ok=False, text="Refused: the bank voltage is 16.20 V."
    )
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert any("16.20 V" in m for m in rig.messages("warning"))
    assert not last_arm(rig).armed


def test_arm_state_is_published_only_on_change(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    n = len(rig.of(out.ArmState))
    for k in range(10):
        rig.at(20.0 + k)
    assert len(rig.of(out.ArmState)) == n
    assert isinstance(rig.of(out.ArmState)[-1], out.ArmState)
    assert all(isinstance(e.t_ns, int) for e in rig.of(out.ArmState))


def test_arm_state_gives_the_arm_time_setting(tmp_path: Path) -> None:
    """``ArmState.arm_time_s`` (appended for the settings window): the arm time of the app."""
    rig, _ = make(tmp_path)
    assert last_arm(rig).arm_time_s == 300
    n = len(rig.of(out.ArmState))
    rig.core.handle(cmd.SetArmTime(120))
    assert len(rig.of(out.ArmState)) == n + 1  # a change of the setting is published at once
    assert last_arm(rig).arm_time_s == 120 and not last_arm(rig).armed
    rig.core.handle(cmd.SetArmTime(601))  # refused: no change, nothing new
    assert len(rig.of(out.ArmState)) == n + 1 and last_arm(rig).arm_time_s == 120
