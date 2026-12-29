"""Owner rule: ``stop`` always goes at once (review N10, N11, round 2 of the app fixes).

``stop`` has its own job runner and goes through the SafeLink. It never waits behind the tee
watcher settings of an arm, behind an arm command that waits for the ArmLink send lock, or
behind a request that waits for its ack (the link client writes each line at once). These
tests use real threads and a slow fake controller, and measure the times.
"""

from __future__ import annotations

import contextlib
import queue
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core_rig import Rig as CoreRig
from core_rig import reply

from flopshot.core import outputs as out
from flopshot.core.arm import TAG_STOP, ArmManager
from flopshot.core.jobs import JobDone, JobRunner
from flopshot.core.safety import SafeLink
from flopshot.core.tee_fw import TeeWant, apply_firmware_settings
from flopshot.link.client import LinkClient, Reply
from flopshot.link.protocol import dumps_record, parse_line
from flopshot.link.transport import Transport, TransportError

#: "At once": the stop line is on the wire within this time after Esc.
AT_ONCE_S = 0.4


class SlowLink:
    """A fake controller link for many threads: each command is logged with its time;
    ``slow`` gives the time that a command waits before its ack."""

    def __init__(self, slow: Mapping[str, float]) -> None:
        self.t0 = time.monotonic()
        self.slow = dict(slow)
        self.log: list[tuple[float, str]] = []
        self.lock = threading.Lock()
        self.settings: dict[str, Any] = {
            "watch_hz": 0,
            "watch_flash_div": 0,
            "watch_flash_width_us": 12,
            "ball_gate": 0,
            "ball_hold_s": 120,
        }

    def request(self, command: str, timeout: float | None = None, **_: Any) -> Reply:
        with self.lock:
            self.log.append((time.monotonic() - self.t0, command))
        words = command.split()
        wait = self.slow.get(command, self.slow.get(words[0], 0.0))
        if wait:
            time.sleep(wait)
        if words[0] == "get":
            return reply("get", settings=dict(self.settings))
        if words[0] == "set":
            self.settings[words[1]] = int(words[2])
        return reply(words[0], text="ok")

    def commands(self) -> list[str]:
        with self.lock:
            return [c for _, c in self.log]

    def time_of(self, command: str) -> float:
        with self.lock:
            return next(t for t, c in self.log if c == command)


class Host:
    """The core as the arm manager sees it (the test thread is the core thread)."""

    def __init__(self) -> None:
        self.link_ready = True
        self.hello = parse_line(
            dumps_record({"t": "hello", "fw": "0.5.0", "proto": 3, "now_us": 1, "boot": 7})
        )
        self.no_arm = False
        self.messages: list[str] = []
        self.events: list[out.CoreEvent] = []
        self.prep_fn: Any = None
        self.prepared: list[object] = []

    @property
    def ending(self) -> bool:
        return False

    def now_ns(self) -> int:
        return time.monotonic_ns()

    def emit(self, event: out.CoreEvent) -> None:
        self.events.append(event)

    def info(self, source: str, text: str) -> None:
        self.messages.append(text)

    warn = error = info

    def known_settings(self) -> Mapping[str, Any] | None:
        return None

    def record_in_progress(self) -> bool:
        return False

    def drop_queued_trig(self) -> None:
        pass

    def tee_may_open(self) -> str:
        return ""

    def tee_arm_prep(self) -> Any:
        return self.prep_fn

    def tee_arm_prepared(self, prep: object) -> None:
        self.prepared.append(prep)

    def tee_user_arm(self) -> None:
        pass


class Rig:
    """An arm manager with its real job runners; ``pump`` gives the results to it."""

    def __init__(self, link: SlowLink) -> None:
        self.link = link
        self.host = Host()
        self.done: queue.Queue[JobDone] = queue.Queue()
        self.arm = ArmManager(
            self.host,  # type: ignore[arg-type]
            link,
            JobRunner(self.done.put, "test-arm-jobs"),
            gate_jobs=JobRunner(self.done.put, "test-gate-jobs"),
            stop_jobs=JobRunner(self.done.put, "test-stop-jobs"),
        )
        # The session start: the controller confirms IDLE (the start stop is not tested here).
        self.arm.on_state(self.host.now_ns(), "idle", None, None, False, None)

    def pump(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            with contextlib.suppress(queue.Empty):
                self.arm.on_job(self.done.get(timeout=min(left, 0.02)))

    def pump_until(self, cond: Any, seconds: float = 5.0) -> None:
        end = time.monotonic() + seconds
        while not cond() and time.monotonic() < end:
            self.pump(0.01)
        assert cond()

    def armed(self) -> None:
        """The app's normal arm (the ack of Ready)."""
        self.arm.ready()
        self.pump_until(lambda: self.arm.owned)

    def close(self) -> None:
        self.arm.shutdown()
        self.arm.close_jobs(5.0)


def test_stop_does_not_wait_behind_an_arm_command_that_waits_for_ball_present() -> None:
    """Review N11 (the reviewer's proof, inverted): 'ball present' waits 1.5 s for its ack and
    holds the ArmLink send lock; a user extension waits for that lock; Esc: 'stop' goes at
    once, and the extension does not go after it."""
    link = SlowLink({"ball present": 1.5})
    rig = Rig(link)
    try:
        rig.armed()
        assert rig.arm.ball_present()
        rig.pump_until(lambda: "ball present" in link.commands())
        rig.arm.ready()  # R: a user extension, it waits for the ArmLink send lock
        time.sleep(0.1)
        esc = time.monotonic() - link.t0
        rig.arm.stop("user")
        rig.pump_until(lambda: "stop" in link.commands(), 1.0)
        assert link.time_of("stop") - esc < AT_ONCE_S
        rig.pump(2.0)  # 'ball present' ends; the extension job checks the rules again
        commands = link.commands()
        assert commands[commands.index("stop") :] == ["stop"]  # no arm command after it
        assert rig.arm.controller == "idle" and not rig.arm.stop_pending
    finally:
        rig.close()


def test_stop_does_not_wait_for_the_tee_watcher_settings_of_an_arm() -> None:
    """Review N10: the settings before an arm take seconds (each 'set' 0.4 s here); Esc:
    'stop' goes at once, the settings stop at the stop intention, the arm does not go."""
    link = SlowLink({"set": 0.4})
    rig = Rig(link)
    want = TeeWant(True, True, "trigger", "", 7)
    arm = rig.arm
    rig.host.prep_fn = lambda safe: apply_firmware_settings(safe, want, lambda: arm.stop_pending)
    try:
        t_r = time.monotonic()
        arm.ready()
        rig.pump_until(lambda: any(c.startswith("set ") for c in link.commands()), 2.0)
        esc = time.monotonic() - link.t0
        arm.stop("user")
        rig.pump_until(lambda: "stop" in link.commands(), 1.0)
        assert link.time_of("stop") - esc < AT_ONCE_S
        rig.pump_until(lambda: rig.host.prepared, 3.0)
        prep = rig.host.prepared[-1]
        assert getattr(prep, "cancelled", False) is True
        sets = [c for c in link.commands() if c.startswith("set ")]
        assert len(sets) <= 2  # the plan has 5: it stopped
        assert not [c for c in link.commands() if c.startswith("ready")]
        assert time.monotonic() - t_r < 3.0
        assert arm.controller == "idle"
    finally:
        rig.close()


def test_an_arm_command_that_crosses_the_stop_gets_one_more_stop() -> None:
    """An arm command that was on its way when 'stop' came can reach the controller after
    the stop: one more 'stop' after its ack, and the stop intention stays until then (a doubt
    shows as armed)."""
    link = SlowLink({"ready": 0.6})
    rig = Rig(link)
    arm = rig.arm
    try:
        arm.ready()
        rig.pump_until(lambda: "ready 300" in link.commands(), 1.0)
        arm.stop("user")  # the stop ack (at once) comes before the ack of the arm command
        rig.pump_until(lambda: "stop" in link.commands() and arm._stops_out == 0, 1.0)
        assert arm.stop_pending and arm.state == "stopped"  # not "idle" yet
        rig.pump_until(lambda: link.commands().count("stop") == 2, 2.0)
        rig.pump_until(lambda: arm._stops_out == 0 and not arm.stop_pending, 1.0)
        assert link.commands()[-3:] == ["ready 300", "stop", "stop"]
        assert arm.controller == "idle" and not arm.owned
    finally:
        rig.close()


# ====================================================================== the link client


class FakeController(Transport):
    """A transport with a tiny controller behind it: the hello, the clock, and an ack for
    each request; the ack of ``ball present`` comes after ``gate_wait_s``."""

    def __init__(self, gate_wait_s: float) -> None:
        super().__init__()
        self.gate_wait_s = gate_wait_s
        self.out: queue.Queue[bytes] = queue.Queue()
        self.written: list[tuple[float, str]] = []
        self.t0 = time.monotonic()
        self._open = False

    @property
    def name(self) -> str:
        return "fake"

    @property
    def is_open(self) -> bool:
        return self._open

    def open(self) -> None:
        self._open = True

    def close(self) -> None:
        self._open = False

    def _read_some(self, timeout: float) -> bytes:
        if not self._open:
            raise TransportError("closed")
        try:
            return self.out.get(timeout=timeout)
        except queue.Empty:
            return b""

    def _send(self, record: dict[str, Any]) -> None:
        self.out.put((dumps_record(record) + "\n").encode())

    def _write_bytes(self, data: bytes) -> None:
        line = data.decode().strip()
        self.written.append((time.monotonic() - self.t0, line))
        if line == "info":
            self._send({"t": "hello", "fw": "0.5.0", "proto": 3, "now_us": 1, "boot": 7})
            return
        req_text, command = line.split(" ", 1)
        req = int(req_text[1:])
        word = command.split()[0]
        ack: dict[str, Any] = {"t": "ack", "req": req, "cmd": word, "ok": True, "text": "ok"}
        if word == "clock":
            ack["now_us"] = int((time.monotonic() - self.t0) * 1e6)
        if command == "ball present":
            threading.Timer(self.gate_wait_s, self._send, args=(ack,)).start()
        else:
            self._send(ack)

    def time_of(self, command: str) -> float:
        return next(t for t, line in self.written if line.endswith(" " + command))


def test_the_client_writes_stop_at_once_while_ball_present_waits_for_its_ack() -> None:
    """Review N11: the link client serialises only the writes. A 'stop' from another thread
    is written at once and gets its ack while 'ball present' waits 1.5 s for its ack."""
    transport = FakeController(gate_wait_s=1.5)
    client = LinkClient(transport, clock_interval_s=None, clock_tries=2)
    client.start()
    try:
        assert client.wait_ready(5.0)
        results: dict[str, float] = {}

        def gate() -> None:
            client.request("ball present")
            results["ball present"] = time.monotonic() - transport.t0

        worker = threading.Thread(target=gate)
        worker.start()
        while not any(line.endswith("ball present") for _, line in transport.written):
            time.sleep(0.001)
        esc = time.monotonic() - transport.t0
        stop_reply = SafeLink(client).request("stop")
        results["stop"] = time.monotonic() - transport.t0
        assert stop_reply.ok
        assert transport.time_of("stop") - esc < AT_ONCE_S
        assert results["stop"] - esc < AT_ONCE_S  # its ack too: no wait for the other one
        worker.join(5.0)
        assert results["ball present"] > results["stop"] + 1.0
    finally:
        client.stop()


def test_the_stop_runner_is_not_the_arm_runner(tmp_path: Path) -> None:
    """The core gives the arm manager a runner of its own for 'stop'."""
    rig = CoreRig(tmp_path)
    arm = rig.core.arm
    assert arm._stop_jobs is rig.stop_jobs and arm._stop_jobs is not arm._jobs
    assert arm._stop_jobs is not arm._gate_jobs
    rig.ready()
    assert rig.stop_jobs.tags == [TAG_STOP] and TAG_STOP not in rig.arm_jobs.tags
