"""The command ``ready extend [seconds]`` of the simulated controller (issue #50, protocol 5).

It extends a normal arm that runs. It never starts an arm. The simulators of the protocols
before 5 refuse it, as the old firmware does. The simulator is not the firmware.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

import pytest

from flopshot.sim import controller
from flopshot.sim.controller import SimController
from flopshot.sim.output import SimFaults, SimOutput

NOT_ARMED = "Refused: The strobe is not armed."
BENCH = "Refused: A bench arm cannot be extended."
EXTEND_TEXTS = ("ready extend", "ready extend 1", "ready extend 60", "ready extend 600")


class Rig:
    """A simulated controller without a thread and without a port: the test makes each step.
    The time of the controller is the time of the computer plus ``skip``."""

    def __init__(self, proto: int = controller.PROTO) -> None:
        self.ctl = SimController(SimOutput(SimFaults()), seed=1, proto=proto)
        self.req = 0
        self.lines: list[dict] = []
        send = self.ctl._send_record

        def keep(record: dict) -> None:
            self.lines.append(json.loads(json.dumps(record)))
            send(record)

        self.ctl._send_record = keep  # type: ignore[method-assign]
        self.skipped_us = 0
        now_us = self.ctl.clock.now_us
        self.ctl.clock.now_us = lambda: now_us() + self.skipped_us  # type: ignore[method-assign]

    def ask(self, command: str) -> dict:
        """The ``ack`` of a command."""
        self.req += 1
        self.ctl.handle_line(f"@{self.req} {command}")
        for _ in range(1000):
            acks = [r for r in self.lines if r["t"] == "ack" and r["req"] == self.req]
            if acks:
                return acks[0]
            self.ctl._step()
            time.sleep(0.001)
        raise AssertionError(f"no ack of {command!r}")

    def skip(self, seconds: float) -> None:
        self.skipped_us += round(seconds * 1e6)

    def armed(self) -> bool:
        """The strobe is armed: the arm runs and its end time did not pass. (The sequencer
        finds the end of the arm time at its next step.)"""
        return self.ctl.armed and self.ctl.clock.now_us() < self.ctl._arm_end_us

    def arm(self) -> tuple:
        """All that a ``ready`` can change."""
        c = self.ctl
        return (c.armed, c.mode, c.seq, c._arm_end_us, c._last_user_us)

    def refused(self, command: str, text: str | None = None) -> None:
        """The command is refused, sends only its ``ack`` and does not change the arm."""
        before = self.arm()
        self.lines.clear()
        ack = self.ask(command)
        assert ack["ok"] is False and ack["cmd"] == "ready", ack
        if text is not None:
            assert ack["text"] == text
        assert [r["t"] for r in self.lines] == ["ack"]
        assert self.arm() == before


def help_text(rig: Rig) -> str:
    """The console text of ``help``: it is not in the ``ack`` (controller-link.md 7.10)."""
    texts: list[str] = []
    rig.ctl._send_text = texts.append  # type: ignore[method-assign]
    assert rig.ask("help")["text"] == ""
    return "\n".join(texts)


def test_hello_gives_the_versions() -> None:
    for proto, fw in (
        (9, "0.13.0-sim"),
        (10, "0.14.0-sim"),
        (11, "0.15.1-sim"),
        (8, "0.12.0-sim"),
        (7, "0.11.0-sim"),
        (6, "0.8.0-sim"),
        (5, "0.7.0-sim"),
        (4, "0.6.1-sim"),
        (3, "0.5.0-sim"),
        (2, "0.4.0-sim"),
    ):
        rig = Rig(proto)
        rig.ask("info")
        hello = next(r for r in rig.lines if r["t"] == "hello")
        assert (hello["fw"], hello["proto"]) == (fw, proto)
    assert Rig().ctl.proto == controller.PROTO == max(controller.PROTOS)


@pytest.mark.parametrize("command", EXTEND_TEXTS)
def test_refused_in_idle(command: str) -> None:
    rig = Rig()
    rig.refused(command, controller.REASON_EXTEND_ONLY)
    assert not rig.ctl.armed and rig.ctl.seq == "idle"


@pytest.mark.parametrize("command", EXTEND_TEXTS)
def test_refused_in_bench_arm(command: str) -> None:
    rig = Rig()
    assert rig.ask("ready bench 60")["ok"]
    rig.refused(command, BENCH)
    assert rig.ctl.mode == "bench"


@pytest.mark.parametrize(("command", "seconds"), [("ready extend 90", 90), ("ready extend", 30)])
def test_extends_a_normal_arm(command: str, seconds: int) -> None:
    rig = Rig()
    assert rig.ask("ready 60")["ok"]
    end, user = rig.ctl._arm_end_us, rig.ctl._last_user_us
    rig.skip(10)
    rig.lines.clear()
    ack = rig.ask(command)
    assert ack["ok"] and ack["cmd"] == "ready"
    assert ack["text"].splitlines() == [
        f"User extension: the strobe stays armed for {seconds} s from now.",
        "Automatic extensions are permitted for 3600 s more.",
    ]
    assert [r["t"] for r in rig.lines] == ["state", "ack"]  # the state record comes first
    state = rig.lines[0]
    assert (state["state"], state["mode"], state["seconds"]) == ("ready", "normal", seconds)
    assert rig.ctl._last_user_us >= user + 10_000_000
    assert rig.ctl._arm_end_us == rig.ctl._last_user_us + seconds * 1_000_000 != end


def test_automatic_extensions_are_permitted_again() -> None:
    rig = Rig()
    assert rig.ask("set auto_limit_s 20")["ok"]
    assert rig.ask("ready 600")["ok"]
    rig.skip(21)
    rig.refused("ready auto 5")
    assert rig.ask("ready extend 600")["ok"]
    rig.skip(15)
    assert rig.ask("ready auto 60")["ok"]
    # The automatic extension ends auto_limit_s after the extend-only command.
    assert rig.ctl._arm_end_us == rig.ctl._last_user_us + 20_000_000


def test_extends_during_a_shot_and_the_lock_out() -> None:
    rig = Rig()
    assert rig.ask("set lockout_ms 5000")["ok"]
    assert rig.ask("ready 60")["ok"]
    assert rig.ask("trig")["ok"]
    assert rig.ctl.seq == "shot"
    assert rig.ask("ready extend 100")["ok"]
    assert rig.ctl.seq == "shot"
    rig.skip(1)
    rig.ctl._step()
    assert rig.ctl.seq == "lockout"
    assert rig.ask("ready extend 200")["ok"]
    assert rig.ctl.seq == "lockout" and rig.ctl.armed


def _stop(rig: Rig) -> None:
    assert rig.ask("stop")["ok"]


def _disarm(rig: Rig) -> None:
    assert rig.ask("disarm")["ok"]


def _fault(rig: Rig) -> None:
    rig.ctl.inject_fault()


def _arm_end(rig: Rig) -> None:
    rig.skip(61)


@pytest.mark.parametrize("end", [_stop, _disarm, _fault, _arm_end])
@pytest.mark.parametrize("in_shot", [False, True])
def test_never_arms_after_the_end_of_an_arm(end: Callable[[Rig], None], in_shot: bool) -> None:
    """Directly after the end of the arm (the sequencer is possibly not IDLE yet), and later."""
    rig = Rig()
    assert rig.ask("ready 60")["ok"]
    if in_shot:
        assert rig.ask("trig")["ok"]
    end(rig)
    ack = rig.ask("ready extend 60")
    assert not ack["ok"] and ack["text"] in (NOT_ARMED, controller.REASON_EXTEND_ONLY)
    assert not rig.armed()
    for _ in range(5):
        rig.skip(10)
        rig.ctl._step()
        assert not rig.armed()
    assert rig.ctl.seq == "idle"
    for command in EXTEND_TEXTS:
        rig.refused(command, controller.REASON_EXTEND_ONLY)
    assert not rig.ctl.armed
    assert rig.ask("ready 60")["ok"]  # a new 'ready' arms


def test_not_armed_before_the_sequencer_is_idle() -> None:
    """A fault in a shot: the strobe is disarmed and the sequencer still runs."""
    rig = Rig()
    assert rig.ask("ready 60")["ok"]
    assert rig.ask("trig")["ok"]
    rig.ctl.inject_fault()
    assert rig.ctl.seq != "idle" and not rig.ctl.armed
    rig.refused("ready extend 60", NOT_ARMED)


WRONG = ("0", "601", "-1", "+5", "1.5", "1e2", "x", "extend", "auto", "bench")


@pytest.mark.parametrize("armed", [False, True])
def test_wrong_arguments(armed: bool) -> None:
    rig = Rig()
    if armed:
        assert rig.ask("ready 60")["ok"]
    for word in WRONG:
        rig.refused(f"ready extend {word}", controller.REASON_ARM_TIME)
    for args in ("extend 60 60", "extend bench 60", "bench extend 60", "auto extend 60"):
        rig.refused(f"ready {args}", controller.READY_USAGE)
    rig.refused("ready EXTEND", controller.REASON_ARM_TIME)
    assert rig.ctl.armed is armed


@pytest.mark.parametrize("proto", [2, 3, 4])
@pytest.mark.parametrize("arm", [None, "ready 60", "ready bench 60"])
def test_old_firmware_refuses_it(proto: int, arm: str | None) -> None:
    rig = Rig(proto)
    if arm is not None:
        assert rig.ask(arm)["ok"]
    rig.skip(5)
    rig.refused("ready extend", controller.REASON_ARM_TIME)
    rig.refused("ready extend 60", controller.READY_USAGE_4)
    assert rig.ctl.armed is (arm is not None)
    assert "extend" not in help_text(rig)


def test_the_help_names_the_form() -> None:
    assert "ready [bench|auto|extend] [seconds]" in help_text(Rig())
