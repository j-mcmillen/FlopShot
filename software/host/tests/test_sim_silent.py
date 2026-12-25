"""The fault ``silent`` of the simulated controller (issue #426): the socket stays open, but no
line goes to the client. The tests use a plain socket, not the link client."""

from __future__ import annotations

import json
import select
import socket
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from flopshot.link.transport import LineSplitter
from flopshot.sim import SimFaults, SimServer
from flopshot.sim import cli as sim_cli
from flopshot.sim.cli import build_parser, run_silence
from flopshot.sim.output import DUMP_QUEUE, SimOutput


def _wait_until(cond: Callable[[], bool], what: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > deadline:
            pytest.fail(f"timed out: {what}")
        time.sleep(0.002)


class RawClient:
    """A plain TCP client of the simulator."""

    def __init__(self, port: int) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.received = 0  # bytes
        self._splitter = LineSplitter()
        self._lines: list[str] = []

    def write(self, *lines: str) -> None:
        self.sock.sendall("".join(f"{line}\n" for line in lines).encode())

    def lines_until(self, last: Callable[[dict[str, Any]], bool]) -> list[str]:
        """All lines that are not empty, up to the first record for which ``last`` is true."""
        got: list[str] = []
        while True:
            while self._lines:
                line = self._lines.pop(0)
                if not line:
                    continue
                got.append(line)
                if line.startswith("@") and last(json.loads(line[1:])):
                    return got
            data = self.sock.recv(65536)
            assert data, "the simulator closed the connection"
            self.received += len(data)
            self._lines += self._splitter.feed(data)

    def ack(self, req: int) -> tuple[dict[str, Any], list[str]]:
        """The ack of a request, and all lines that came up to it."""
        got = self.lines_until(lambda r: r["t"] == "ack" and r["req"] == req)
        return json.loads(got[-1][1:]), got

    def nothing_received(self) -> bool:
        """No byte, and no end of the connection (that also makes the socket readable)."""
        return not self._lines and not select.select([self.sock], [], [], 0.05)[0]


@pytest.fixture
def raw(sim: SimServer) -> Iterator[RawClient]:
    client = RawClient(sim.port)
    client.write("@1 clock")
    assert client.ack(1)[0]["ok"]  # the link operates before the fault
    # The sender adds to ``bytes_sent`` after its write: the ack can be here before that.
    # ``idle()`` looks only at the queues and does not tell it.
    _wait_until(
        lambda: sim.output.idle() and sim.output.bytes_sent >= client.received,
        "the ack is counted",
    )
    yield client
    client.sock.close()


def test_silent_sends_no_byte_and_keeps_the_socket_open(sim: SimServer, raw: RawClient) -> None:
    sent = sim.output.bytes_sent
    sim.faults.silent = True
    raw.write("@2 info", "@3 clock", "status")  # a hello record, acks and console text
    _wait_until(lambda: "status" in sim.controller.lines_received, "the commands arrive")
    sim.controller.inject_fault()  # records without a request
    _wait_until(lambda: sim.output.lines_dropped >= 5 and sim.output.idle(), "the lines are lost")
    assert raw.nothing_received()
    assert sim.output.bytes_sent == sent
    raw.write("@4 clock")  # the write succeeds and the simulator reads it
    _wait_until(lambda: "@4 clock" in sim.controller.lines_received, "the simulator reads")
    assert raw.nothing_received()
    assert sim.output.attached and sim.connections == 1


def test_a_new_connection_is_also_silent(sim: SimServer, raw: RawClient) -> None:
    sim.faults.silent = True
    second = RawClient(sim.port)
    try:
        second.write("@2 info")
        _wait_until(lambda: sim.output.lines_dropped >= 1, "the answer is lost")
        assert second.nothing_received()
        sim.faults.silent = False
        second.write("@3 clock")
        assert second.ack(3)[0]["ok"]
    finally:
        second.sock.close()


def test_commands_are_executed_and_only_new_lines_arrive(sim: SimServer, raw: RawClient) -> None:
    """The known limit: a silent controller still executes the commands."""
    sim.faults.silent = True
    raw.write("@2 set auto_limit_s 77", "@3 ready 60", "@4 clock")
    _wait_until(lambda: "@4 clock" in sim.controller.lines_received, "the commands arrive")
    _wait_until(lambda: sim.controller.armed, "the simulator is armed")
    # Three acks and the state record of the arm.
    _wait_until(lambda: sim.output.lines_dropped >= 4 and sim.output.idle(), "the lines are lost")
    sim.faults.silent = False
    raw.write("@5 get auto_limit_s")
    ack, lines = raw.ack(5)
    assert len(lines) == 1, lines  # no old line comes first
    assert ack["ok"] and ack["settings"]["auto_limit_s"] == 77
    raw.write("@6 stop")
    state = json.loads(raw.lines_until(lambda r: r["t"] == "state")[-1][1:])
    assert state["state"] == "idle"  # it was armed: the stop gives a state record


def test_a_dump_while_silent_ends(sim: SimServer, raw: RawClient) -> None:
    _wait_until(lambda: sim.controller.clock.now_us() > 400_000, "some radar data")
    sim.faults.silent = True
    raw.write("@2 dump 1")
    # More lost lines than the queue of the dump has places: the dump task did not stop there.
    _wait_until(lambda: sim.output.lines_dropped > DUMP_QUEUE + 1, "the dump runs")
    _wait_until(lambda: not sim.controller.dump_active and sim.output.idle(), "the dump ends")
    assert raw.nothing_received()
    sim.faults.silent = False
    raw.write("@3 dump 1")
    lines = raw.lines_until(lambda r: r["t"] == "dump_end")
    records = [json.loads(line[1:]) for line in lines]
    # The ack, then only the lines of the second dump.
    assert [r["t"] for r in records[:2]] == ["ack", "dump"] and records[1]["dump"] == 2
    assert [r["t"] for r in records].count("dump") == 1 and records[-1]["dump"] == 2


def test_lines_dropped_counts_and_a_lost_line_has_no_delay() -> None:
    """Each line counts one time. The delays of a slow link are only for lines that go out."""
    output = SimOutput(SimFaults(silent=True, line_delay_s=10.0, rate_bytes_per_s=1.0))
    try:
        for i in range(10):
            output.send(f"line {i}", "text")
        for i in range(3 * DUMP_QUEUE):
            assert output.send_dump(f"dump {i}", "dump_radar", lambda: False)
        _wait_until(lambda: output.lines_dropped == 10 + 3 * DUMP_QUEUE, "all lines are lost")
        assert output.bytes_sent == 0
    finally:
        output.close()


def test_a_line_made_while_silent_is_lost_if_the_sender_is_late() -> None:
    """The sender takes the line only after the fault is off: the line must not go out."""
    ours, theirs = socket.socketpair()
    in_filter, go_on = threading.Event(), threading.Event()

    def hold(kind: str, line: str) -> bool:
        if line == "first":
            in_filter.set()
            go_on.wait(5)
        return False

    faults = SimFaults(drop_filter=hold)
    output = SimOutput(faults)
    try:
        output.attach(theirs)
        output.send("first", "text")
        assert in_filter.wait(5)  # the sender is busy
        faults.silent = True
        output.send("old", "text")
        assert output.send_dump("old dump", "dump", lambda: False)
        faults.silent = False
        output.send("new", "text")
        go_on.set()
        ours.settimeout(5)
        data = b""
        while b"new\r\n" not in data:
            data += ours.recv(100)
        _wait_until(lambda: output.lines_dropped == 2, "the old lines are lost")
        assert data == b"first\r\nnew\r\n"
    finally:
        go_on.set()
        output.close()
        ours.close()
        theirs.close()


def test_a_line_that_waits_when_the_fault_starts_is_lost() -> None:
    """The line was made before the fault, and the sender takes it after the start."""
    ours, theirs = socket.socketpair()
    in_filter, go_on = threading.Event(), threading.Event()

    def hold(kind: str, line: str) -> bool:
        if line == "first":
            in_filter.set()
            go_on.wait(5)
        return False

    faults = SimFaults(drop_filter=hold)
    output = SimOutput(faults)
    try:
        output.attach(theirs)
        output.send("first", "text")
        assert in_filter.wait(5)  # the sender is busy
        output.send("waits", "text")
        faults.silent = True
        go_on.set()
        _wait_until(lambda: output.lines_dropped == 1, "the line that waited is lost")
        faults.silent = False
        output.send("new", "text")
        ours.settimeout(5)
        data = b""
        while b"new\r\n" not in data:
            data += ours.recv(100)
        assert b"waits" not in data
    finally:
        go_on.set()
        output.close()
        ours.close()
        theirs.close()


def test_options_of_the_command_line(capsys: pytest.CaptureFixture[str]) -> None:
    args = build_parser().parse_args([])
    assert (args.silent, args.silent_after, args.silent_for) == (False, None, None)
    args = build_parser().parse_args(["--silent", "--silent-for", "2.5"])
    assert args.silent and args.silent_for == 2.5
    assert build_parser().parse_args(["--silent-after", "30"]).silent_after == 30
    for bad in (
        ["--silent", "--silent-after", "3"],
        ["--silent-after", "0"],
        ["--silent-for", "x"],
    ):
        with pytest.raises(SystemExit):
            build_parser().parse_args(bad)
    with pytest.raises(SystemExit):
        sim_cli.main(["--port", "0", "--silent-for", "3"])  # stops before the server starts
    assert "--silent-for needs --silent or --silent-after" in capsys.readouterr().err


@pytest.mark.parametrize("option", [["--silent"], ["--silent-after", "0.01"]])
def test_the_command_sets_the_fault(option: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    servers: list[SimServer] = []

    def make(*args: Any, **kwargs: Any) -> SimServer:
        servers.append(SimServer(*args, **kwargs))
        return servers[-1]

    def wait(close: Callable[[], None]) -> int:
        try:
            _wait_until(lambda: servers[0].faults.silent, "the fault is on")
        finally:
            close()
        return 0

    monkeypatch.setattr(sim_cli, "SimServer", make)
    monkeypatch.setattr(sim_cli, "_wait", wait)
    assert sim_cli.main(["--port", "0", *option]) == 0


def test_silence_starts_and_ends_at_its_times() -> None:
    class Stop(threading.Event):
        """Keeps the state of the fault at each wait, and does not wait."""

        def __init__(self, stop_at: int = 99) -> None:
            super().__init__()
            self.waits: list[tuple[float | None, bool]] = []
            self.stop_at = stop_at

        def wait(self, timeout: float | None = None) -> bool:
            self.waits.append((timeout, faults.silent))
            return len(self.waits) >= self.stop_at

    faults, stop = SimFaults(), Stop()
    run_silence(faults, stop, 30, 20)
    assert stop.waits == [(30, False), (20, True)] and not faults.silent
    faults, stop = SimFaults(), Stop()
    run_silence(faults, stop, 30, None)
    assert stop.waits == [(30, False)] and faults.silent  # it stays on
    faults, stop = SimFaults(), Stop(stop_at=1)
    run_silence(faults, stop, 30, 20)
    assert len(stop.waits) == 1 and not faults.silent  # the simulator stopped first
