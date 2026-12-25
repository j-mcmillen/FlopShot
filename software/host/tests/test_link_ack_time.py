"""The time to the ack while a slow dump holds the port (issue #429, controller link 7.1).

The simulated controller has the fault ``busy_wait_s``: during a dump, each ``ack`` and each
``state`` record waits behind the dump lines. The old time-out of the app (0.5 s) was shorter
than the wait of the firmware for the port (0.6 s). The times are compared with the source in
``software/firmware/main``."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from firmware_source import FIRMWARE_MAIN
from helpers import drain
from test_core_arm_sim import arm_state, push_ready, sent, wait_for

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.tee_fw import TEE_ACK_S, TEE_SETTINGS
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
from flopshot.sim import controller as sim_controller
from flopshot.sim.cli import build_parser
from flopshot.sim.output import LOCK_WAIT_S, SimFaults, SimOutput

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
    assert client.request("dump 5").ok
    _busy(sim.faults)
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
    for command in ("stop", "disarm", "get", "dump 10", "set flash_count 4", "calframes 8"):
        assert ack_timeout(command) * 1000 == pytest.approx(text + record + margin)
    for command in ("ready 300", "ready extend 300", "ready auto 300", "ready bench 60"):
        assert ack_timeout(command) * 1000 == pytest.approx(record + text + record + margin)
    assert set(TEE_SETTINGS) == link.WATCH_SETTINGS
    for name in TEE_SETTINGS:
        assert ack_timeout(f"set {name} 1") * 1000 == pytest.approx(idle + text + record + margin)
    assert ack_timeout("set watch_hz 0") == TEE_ACK_S
    assert _define_ms("LINK_LOCK_WAIT_MS") == LOCK_WAIT_S * 1000


COMMANDS = ("ready 60", "ready extend 60", "set flash_count 4", "stop")


def test_the_commands_get_their_ack_during_a_slow_dump(sim: SimServer, busy: LinkClient) -> None:
    for command in COMMANDS:
        t0 = time.monotonic()
        reply = busy.request(command)
        took = time.monotonic() - t0
        assert reply.ok, reply.text
        assert took > OLD_S, f"{command}: the port was not busy ({took:.3f} s)"
    assert sim.controller.dump_active and any(_radar(busy))  # the dump did not end
    assert not sim.controller.armed


def test_the_old_time_out_was_too_short(sim: SimServer, busy: LinkClient) -> None:
    for command in COMMANDS:
        with pytest.raises(RequestTimeout):
            busy.request(command, timeout=OLD_S)
        # The controller did the command: only the ack was late.
        assert sim.controller.lines_received[-1].endswith(command)
        time.sleep(1.0)  # the late records go out before the next command
    assert sim.controller.dump_active and not sim.controller.armed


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


def test_cli_option() -> None:
    assert build_parser().parse_args([]).busy_wait_ms == 0.0
    assert build_parser().parse_args(["--busy-wait-ms", "600"]).busy_wait_ms == 600.0


def test_stop_of_the_app_during_a_slow_dump_goes_one_time(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    """With the old time-out, the app told that the stop got no answer and sent it again."""
    from integration_rig import start_app

    s, ctl = arm_sim_setup, arm_sim_setup.server.controller
    app, events = start_app(tmp_path, s)
    try:
        push_ready(app)
        arm_state(events, "armed")
        app.command(cmd.MissedShot())
        wait_for(lambda: ctl.dump_active)
        _busy(s.server.faults)
        time.sleep(0.3)
        before = len(sent(s))
        idle = len(events.of(out.ArmState, pred=lambda e: e.state == "idle"))
        app.command(cmd.Stop())
        arm_state(events, "idle", idle + 1)
        time.sleep(2 * OLD_S)
        assert [c for c in sent(s)[before:] if c == "stop"] == ["stop"]
        assert ctl.dump_active and not ctl.armed
        assert not events.of(out.Message, pred=lambda e: "no ack" in e.text)
    finally:
        s.server.faults.rate_bytes_per_s = s.server.faults.busy_wait_s = 0.0
        app.end()
