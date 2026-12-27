"""The time to the ack while a slow dump holds the port (issue #429, controller link 7.1).

The simulated controller has the fault ``busy_wait_s``: during a dump, each ``ack`` and each
``state`` record waits behind the dump lines. The old time-out of the app (0.5 s) was shorter
than the wait of the firmware for the port (0.6 s). ``stop`` and ``ready`` keep it (decision of
the owner). The times are compared with the source in ``software/firmware/main``."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from firmware_source import FIRMWARE_MAIN
from helpers import drain
from test_core_arm_sim import arm_state, push_ready, sent, wait_for

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import STOP_WAIT_S
from flopshot.core.tee_fw import TEE_ACK_S, TEE_SETTINGS
from flopshot.firmware.update import UpdateTiming
from flopshot.link import client as link
from flopshot.link.client import (
    CLOCK_TIMEOUT_S,
    LineReceived,
    LinkClient,
    NoClockAck,
    Reply,
    RequestTimeout,
    ack_timeout,
)
from flopshot.link.protocol import DumpRadar
from flopshot.runner.simulate import SimSetup
from flopshot.sim import SimServer
from flopshot.sim import cli as sim_cli
from flopshot.sim import controller as sim_controller
from flopshot.sim import output as sim_output
from flopshot.sim.output import LOCK_WAIT_S, SimFaults, SimOutput
from flopshot.sim.settings import CLUB_NAMES, RADAR_NAMES

#: The time-out of the app for each of these commands before issue #429.
OLD_S = 0.5
#: A dump line of approximately 3.8 kB takes approximately 0.1 s. A dump of 5 s then sends its
#: lines until the ring buffer (16 s) overwrites its data: approximately 11 s.
RATE = 40_000.0


@pytest.fixture(autouse=True)
def long_history(monkeypatch: pytest.MonkeyPatch) -> None:
    """The controller started 12 s ago: a dump has all its data."""
    monkeypatch.setattr(sim_controller, "BOOT_START_US", 12_000_000)


def _define_ms(name: str) -> int:
    for file in ("link.h", "dump.h", "settings.c"):
        text = (FIRMWARE_MAIN / file).read_text(encoding="utf-8")
        if m := re.search(rf"#define\s+{name}\s+(\d+)", text):
            return int(m.group(1))
    raise AssertionError(name)


def _busy(faults: SimFaults, wait_s: float = LOCK_WAIT_S) -> None:
    faults.rate_bytes_per_s = RATE
    faults.busy_wait_s = wait_s


@pytest.fixture
def busy(
    long_history: None, sim: SimServer, make_client: Callable[..., LinkClient]
) -> Iterator[LinkClient]:
    """A client whose controller sends a dump of 5 s on a slow, busy port."""
    client = make_client(sim, clock_interval_s=None)
    _busy(sim.faults)  # before the dump: a fast dump could end before a later change
    assert client.request("dump 5").ok
    wait_for(lambda: sum(_radar(client)) > 0)
    yield client
    sim.faults.rate_bytes_per_s = 0.0


def _radar(client: LinkClient) -> list[bool]:
    return [
        isinstance(i, LineReceived) and isinstance(i.item, DumpRadar) for i in drain(client.items)
    ]


def test_the_times_follow_the_firmware_source() -> None:
    record = _define_ms("LINK_LOCK_WAIT_MS") + _define_ms("LINK_WRITE_MS")
    text = _define_ms("DUMP_STALL_MS")
    idle = _define_ms("SETTINGS_IDLE_WAIT_MS")
    margin = link.TIMEOUT_MARGIN_S * 1000
    assert margin > 0
    for command in ("get", "dump 10", "set flash_count 4", "calframes 8"):
        assert ack_timeout(command) * 1000 == pytest.approx(text + record + margin)
    # The decision of the owner: shorter than the firmware on purpose, and not from its times.
    for command in ("stop", "ready", "ready 300", "ready extend 300", "ready auto 300"):
        assert ack_timeout(command) == ack_timeout(command, margin_s=1.0) == OLD_S
    for command in ("ready bench 60", "disarm", "arm bench 30"):
        assert ack_timeout(command) == OLD_S
    assert set(TEE_SETTINGS) == link.WATCH_SETTINGS
    for name in TEE_SETTINGS:
        assert ack_timeout(f"set {name} 1") * 1000 == pytest.approx(idle + text + record + margin)
    assert ack_timeout("set watch_hz 0") == TEE_ACK_S
    assert link.RADAR_DETECTOR_SETTINGS == RADAR_NAMES  # firmware 0.11.0: the same wait for IDLE
    assert link.CLUB_SETTINGS == CLUB_NAMES  # firmware 0.12.0
    for name in RADAR_NAMES | CLUB_NAMES:
        assert ack_timeout(f"set {name} 1") == TEE_ACK_S
    assert _define_ms("LINK_LOCK_WAIT_MS") == LOCK_WAIT_S * 1000


def test_the_waits_that_depend_on_a_time_out() -> None:
    # An arm job waits for the result of a stop on its way: longer than its time-out.
    assert ack_timeout("stop") < STOP_WAIT_S
    # The firmware update asks for the state also while a slow dump runs.
    assert UpdateTiming().request_s >= ack_timeout("status")


#: Commands that do not arm and do not stop, and the commands with the short time-out.
USUAL = ("set flash_count 4", "get")
ARM_AND_STOP = ("ready 60", "ready extend 60", "stop")


def test_the_usual_commands_get_their_ack_during_a_slow_dump(
    sim: SimServer, busy: LinkClient
) -> None:
    for command in USUAL:
        t0 = time.monotonic()
        reply = busy.request(command)
        took = time.monotonic() - t0
        assert reply.ok, reply.text
        assert took > OLD_S, f"{command}: the port was not busy ({took:.3f} s)"
    assert sim.controller.dump_active and any(_radar(busy))  # the dump did not end


def test_the_old_time_out_was_too_short(sim: SimServer, busy: LinkClient) -> None:
    for command in USUAL:
        with pytest.raises(RequestTimeout):
            busy.request(command, timeout=OLD_S)
        # The controller did the command: only the ack was late.
        assert sim.controller.lines_received[-1].endswith(command)
        time.sleep(1.0)  # the late records go out before the next command
    assert sim.controller.dump_active


def test_ready_and_stop_keep_the_short_time_out_during_a_slow_dump(
    sim: SimServer, busy: LinkClient
) -> None:
    """The cost of the rule: "no ack", but the controller did the command."""
    for command in ARM_AND_STOP:
        with pytest.raises(RequestTimeout, match=r"in 0\.5 s$"):
            busy.request(command)
        assert sim.controller.lines_received[-1].endswith(command)
        assert sim.controller.armed == (command != "stop")
        time.sleep(1.0)  # the late records go out before the next command
    assert sim.controller.dump_active


def test_the_clock_measurement_keeps_its_short_time_out(busy: LinkClient) -> None:
    assert CLOCK_TIMEOUT_S == OLD_S
    seen: list[float | None] = []
    request = busy.request

    def spy(command: str, timeout: float | None = None) -> Reply:
        seen.append(timeout)
        return request(command, timeout)

    busy.request = spy  # type: ignore[method-assign]
    with pytest.raises(NoClockAck):
        busy.measure_clock(tries=1)
    assert seen == [CLOCK_TIMEOUT_S]


def test_a_record_that_waits_longer_than_the_firmware_is_dropped(
    sim: SimServer, busy: LinkClient
) -> None:
    sim.faults.busy_wait_s = LOCK_WAIT_S + 0.1
    before = sim.output.lines_dropped
    with pytest.raises(RequestTimeout):
        busy.request("get")
    assert sim.output.lines_dropped == before + 1


def test_without_a_dump_the_busy_port_changes_nothing(
    sim: SimServer, make_client: Callable[..., LinkClient]
) -> None:
    client = make_client(sim, clock_interval_s=None)
    sim.faults.busy_wait_s = LOCK_WAIT_S
    t0 = time.monotonic()
    assert client.request("get").ok
    assert time.monotonic() - t0 < LOCK_WAIT_S


def test_the_records_of_a_command_keep_their_order() -> None:
    """The lines behind a waiting record do not go before it."""
    done = threading.Event()
    output = SimOutput(SimFaults(busy_wait_s=0.2, line_delay_s=0.02))
    order: list[str] = []

    def note(kind: str, line: str) -> bool:
        order.append(line)
        if line == "text":
            done.set()
        return True  # nothing goes to a client

    output.faults.drop_filter = note
    try:
        for k in range(3):
            output.send_dump(f"dump {k}", "dump_radar", lambda: False)
        output.send("ack", "ack")
        output.send("text", "text")
        while not done.is_set():
            output.send_dump("dump", "dump_radar", done.is_set)
    finally:
        output.close()
    own = [line for line in order if not line.startswith("dump")]
    assert own == ["ack", "text"] and order.index("ack") > 3


class QueueRig:
    """The queues of ``SimOutput`` without its thread, with a clock of the test."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, busy_wait_s: float) -> None:
        self.output = SimOutput(SimFaults(busy_wait_s=busy_wait_s))
        self.output.close()
        self.now = 100.0
        clock = SimpleNamespace(monotonic=lambda: self.now)
        monkeypatch.setattr(sim_output, "time", clock)

    def dump(self, line: str, kind: str = "dump_radar") -> None:
        assert self.output.send_dump(line, kind, lambda: False)

    def next(self) -> tuple[str, bool]:
        """The next line, and True if it is lost."""
        line, _kind, lost = self.output._next_line()[:3]
        return line, lost


def test_the_ack_of_dump_does_not_wait_behind_its_own_dump(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The firmware starts the dump after the ack (``cmd_after_ack`` in ``dump.c``)."""
    rig = QueueRig(monkeypatch, LOCK_WAIT_S + 0.1)
    for number in (1, 2):
        rig.output.send(f"ack of dump {number}", "ack")
        rig.dump(f"dump {number}", "dump")
        rig.dump("radar")
        assert rig.next() == (f"ack of dump {number}", False)
        rig.output.send("ack of get", "ack")  # a command during the dump waits
        assert rig.next() == (f"dump {number}", False)
        rig.now += LOCK_WAIT_S + 0.01
        assert rig.next() == ("ack of get", True)
        assert rig.next() == ("radar", False)


@pytest.mark.parametrize("kind", ["ack", "state"])
def test_each_record_of_a_command_waits_its_own_time(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = QueueRig(monkeypatch, LOCK_WAIT_S + 0.1)
    for k in range(3):
        rig.dump(f"radar {k}")
    rig.output.send("first", kind)
    rig.output.send("second", kind)
    assert rig.next() == ("radar 0", False)
    rig.now += LOCK_WAIT_S + 0.01
    assert rig.next() == ("first", True)
    assert rig.next() == ("radar 1", False)  # the second record is not dropped at once
    rig.now += LOCK_WAIT_S + 0.01
    assert rig.next() == ("second", True)


def test_a_restart_forgets_the_wait_of_a_record(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = QueueRig(monkeypatch, LOCK_WAIT_S)
    rig.dump("old radar")
    rig.output.send("old", "ack")
    assert rig.next() == ("old radar", False)
    rig.output.clear()
    rig.now += LOCK_WAIT_S + 0.01
    rig.dump("radar")
    rig.output.send("new", "ack")
    assert rig.next() == ("radar", False)
    assert rig.next() == ("new", False)


def test_the_command_flopshot_sim_makes_the_port_busy(
    monkeypatch: pytest.MonkeyPatch, make_client: Callable[..., LinkClient]
) -> None:
    assert sim_cli.build_parser().parse_args([]).busy_wait_ms == 0.0
    servers: list[SimServer] = []

    def make(*args: Any, **kwargs: Any) -> SimServer:
        servers.append(SimServer(*args, **kwargs))
        return servers[-1]

    def use(close: Callable[[], None]) -> int:
        try:
            client = make_client(servers[0], clock_interval_s=None)
            assert client.request("dump 5").ok
            wait_for(lambda: sum(_radar(client)) > 0)
            with pytest.raises(RequestTimeout):
                client.request("get")  # more than 600 ms: the ack is dropped
            assert servers[0].controller.dump_active and servers[0].output.lines_dropped == 1
        finally:
            servers[0].faults.rate_bytes_per_s = 0.0
            close()
        return 0

    monkeypatch.setattr(sim_cli, "SimServer", make)
    monkeypatch.setattr(sim_cli, "_wait", use)
    assert sim_cli.main(["--port", "0", "--busy-wait-ms", "700", "--rate", str(RATE)]) == 0


def test_the_app_sends_stop_again_during_a_slow_dump_and_ends_not_armed(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    """The ack of ``stop`` comes after the time-out of the app: the second ``stop`` does no
    damage, and the state of the controller decides."""
    from integration_rig import start_app

    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        push_ready(app)
        arm_state(events, "armed")
        _busy(s.server.faults)  # before the dump, so that the dump cannot end before it
        app.command(cmd.MissedShot())
        wait_for(lambda: ctl.dump_active)
        time.sleep(0.3)  # the ack of 'dump' came, and the lines of the dump go
        before = len(sent(s))
        idle = len(events.of(out.ArmState, pred=lambda e: e.state == "idle"))
        app.command(cmd.Stop())
        wait_for(lambda: "stop" in sent(s)[before:] and not ctl.armed)
        events.wait(out.Message, pred=lambda e: "no ack for 'stop'" in e.text)
        arm_state(events, "idle", idle + 1)
        time.sleep(2 * OLD_S)
        assert [c for c in sent(s)[before:] if c == "stop"] == ["stop", "stop"]
        assert ctl.dump_active and not ctl.armed
        last = events.of(out.ArmState)[-1]
        assert last.state == "idle" and not last.armed
    finally:
        s.server.faults.rate_bytes_per_s = s.server.faults.busy_wait_s = 0.0
        app.end()
