"""A controller that does not answer while the port stays open (issue #426): the link client
finds it, closes the port and opens it again. Against the simulated controller, whose lines
are dropped while the ``silent`` event is set."""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import serial
from conftest import ClientFactory
from helpers import drain, wait_item

from flopshot.link import NO_ANSWER_REASON, SILENT_AFTER
from flopshot.link.client import (
    ClockMeasured,
    ControllerRestart,
    LinkClient,
    LinkConnected,
    LinkDisconnected,
    LinkNotConnected,
    LinkProblem,
    LinkReady,
    LinkReleased,
    NoClockAck,
    NotConnectedNotSent,
)
from flopshot.link.transport import SerialTransport, TcpTransport, TransportError, WriteTimeout
from flopshot.sim import SimServer

#: Short times: a measurement without an ack takes 0.3 s, a handshake without a hello 0.15 s.
FAST: dict[str, Any] = {
    "clock_tries": 2,
    "timeout_margin_s": 0.05,
    "hello_timeout_s": 0.05,
    "reconnect_s": 0.1,
}
ON_REQUEST = "a new connection on request"


@pytest.fixture
def silent(sim: SimServer) -> Iterator[threading.Event]:
    """While the event is set, no line of the simulator goes to the client."""
    event = threading.Event()
    sim.faults.drop_filter = lambda kind, line: event.is_set()
    yield event


def _is(kind: type) -> Any:
    return lambda item: isinstance(item, kind)


def _until(q: Any, kind: type, timeout: float = 10.0) -> list[Any]:
    """The items up to and including the first one of ``kind``."""
    out: list[Any] = []

    def seen(item: Any) -> bool:
        out.append(item)
        return isinstance(item, kind)

    wait_item(q, seen, timeout)
    return out


def _count(items: list[Any], kind: type) -> int:
    return sum(isinstance(i, kind) for i in items)


def _fail_measurements(client: LinkClient, number: int) -> None:
    for _ in range(number):
        client.request_clock_update()
        problem = wait_item(client.items, _is(LinkProblem | LinkDisconnected))
        assert isinstance(problem, LinkProblem) and "no clock ack in 2 tries" in problem.text


# --- Rule A: a ready link ---------------------------------------------------------------------


def test_a_ready_link_that_gets_silent_is_closed_one_time(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    client = make_client(sim, **{**FAST, "reconnect_s": 30.0}, clock_interval_s=0.1)
    silent.set()
    drain(client.items)
    items = _until(client.items, LinkDisconnected)
    lost = items[-1]
    assert lost.no_answer and lost.reason.startswith(NO_ANSWER_REASON + ": ")
    assert _count(items, LinkProblem) == SILENT_AFTER == 2
    assert not client.wait_ready(0.0) and not client.connected and not client.transport.is_open
    # reconnect_s is 30 s: no second event, and no new connection before that time.
    time.sleep(0.4)
    assert drain(client.items) == [] and sim.connections == 1


def test_a_good_measurement_starts_the_count_again(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    client = make_client(sim, **FAST, clock_interval_s=None)
    drain(client.items)
    for _ in range(2):
        silent.set()
        _fail_measurements(client, 1)
        silent.clear()
        client.request_clock_update()
        items = _until(client.items, ClockMeasured)
        assert _count(items, LinkDisconnected) == 0
        assert client.wait_ready(0.0) and client.connected
    silent.set()
    _fail_measurements(client, 2)
    assert wait_item(client.items, _is(LinkDisconnected)).no_answer


def test_a_refused_clock_request_is_an_answer(sim: SimServer, make_client: ClientFactory) -> None:
    """The acks arrive without a time (as for a refusal): the measurement fails, but the
    controller answers."""
    client = make_client(sim, **FAST, clock_interval_s=None, silent_after=1)
    request = client.request
    sent = threading.Event()

    def refused(command: str, *args: Any, **kwargs: Any) -> Any:
        sent.set()
        return request("status", *args, **kwargs)  # its ack has no now_us

    client.request = refused  # type: ignore[method-assign]
    drain(client.items)
    client.request_clock_update()
    assert "no clock ack" in wait_item(client.items, _is(LinkProblem)).text
    assert sent.is_set()
    time.sleep(0.3)  # three steps of the reader
    assert client.connected and client.wait_ready(0.0)


def test_the_link_is_ready_again_when_the_controller_answers(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    client = make_client(sim, **FAST, clock_interval_s=0.1)
    silent.set()
    wait_item(client.items, _is(LinkDisconnected), 10.0)
    old = client.relation
    assert old is not None
    silent.clear()
    items = _until(client.items, LinkReady)
    assert _count(items, LinkConnected) >= 1
    ready = items[-1]
    assert ready.relation is not None and ready.relation.measured_ns > old.measured_ns
    assert client.restarts == 0  # the controller did not restart
    assert client.request("get").ok


def test_a_waiting_request_fails_when_the_port_closes(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    client = make_client(sim, **FAST, clock_interval_s=0.1)
    silent.set()
    t0 = time.monotonic()
    with pytest.raises(LinkNotConnected, match=NO_ANSWER_REASON):
        client.request("get", timeout=20.0)
    assert time.monotonic() - t0 < 15.0


# --- Rule B: a connection that does not become ready --------------------------------------------


def test_a_controller_that_is_silent_from_the_start_gives_a_cycle(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    silent.set()
    client = make_client(sim, ready=False, **FAST)
    for _ in range(2):
        items = _until(client.items, LinkDisconnected)
        assert [type(i) for i in items] == [
            LinkConnected,
            *[LinkProblem] * SILENT_AFTER,
            LinkDisconnected,
        ]
        assert items[-1].no_answer and "no hello" in items[-1].reason
        # The usual wait before the next open.
        t_open = wait_item(client.items, _is(LinkConnected)).t_ns
        assert t_open - items[-1].t_ns >= 0.08e9
        client.items.queue.appendleft(items[0])  # the next cycle starts with its open
    silent.clear()
    assert client.wait_ready(10.0)


def test_a_handshake_without_a_clock_ack_counts(sim: SimServer, make_client: ClientFactory) -> None:
    sim.faults.drop_filter = lambda kind, line: kind == "ack"
    client = make_client(sim, ready=False, **FAST)
    items = _until(client.items, LinkDisconnected)
    assert items[-1].no_answer and "no clock ack" in items[-1].reason
    assert _count(items, LinkProblem) == SILENT_AFTER and _count(items, LinkReady) == 0


class _Stalled(TcpTransport):
    """The writes time out while ``stalled`` is set: the controller does not read."""

    stalled = False

    def _write_bytes(self, data: bytes) -> None:
        if self.stalled:
            raise WriteTimeout("Write timeout")
        super()._write_bytes(data)


def test_writes_that_time_out_are_no_answer(sim: SimServer) -> None:
    """A controller that hangs does not take the bytes of the port: the write times out, and
    the port stays open. Rule A finds it, and then rule B."""
    transport = _Stalled("127.0.0.1", sim.port)
    client = LinkClient(transport, **FAST, clock_interval_s=0.1)
    client.start()
    try:
        assert client.wait_ready(5.0)
        transport.stalled = True
        problem = wait_item(client.items, _is(LinkProblem))
        # The measurement stops at the first write that times out, and the text gives the real
        # number of tries (the measurement has 2).
        assert problem.text == "clock relation: no clock ack in 1 try (Write timeout)"
        for text in ("no clock ack", "no hello"):
            lost = wait_item(client.items, _is(LinkDisconnected), 10.0)
            assert lost.no_answer and text in lost.reason and "Write timeout" in lost.reason
        transport.stalled = False
        assert client.wait_ready(10.0)
    finally:
        client.stop()


def test_the_transports_tell_a_write_that_times_out() -> None:
    class Port:
        def write(self, data: bytes) -> int:
            raise serial.SerialTimeoutException("Write timeout")

        def sendall(self, data: bytes) -> None:
            raise TimeoutError("timed out")

    com, tcp = SerialTransport("COM_TEST"), TcpTransport("127.0.0.1", 1)
    com._ser = tcp._sock = Port()  # type: ignore[assignment]
    for transport in (com, tcp):
        with pytest.raises(WriteTimeout):
            transport.write_line("info")


# --- reconnect_now() ----------------------------------------------------------------------------


def test_reconnect_now_while_open_and_not_ready_opens_again_at_once(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    silent.set()
    client = make_client(sim, ready=False, **{**FAST, "reconnect_s": 30.0})
    wait_item(client.items, _is(LinkProblem))  # the next handshake is 30 s later
    silent.clear()
    t0 = time.monotonic()
    client.reconnect_now()
    lost = wait_item(client.items, _is(LinkDisconnected))
    assert lost.reason == ON_REQUEST and not lost.no_answer
    wait_item(client.items, _is(LinkConnected))
    assert client.wait_ready(5.0)
    assert time.monotonic() - t0 < 5.0 and sim.connections == 2


def test_reconnect_now_after_no_answer_ends_the_wait(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    client = make_client(sim, **{**FAST, "reconnect_s": 30.0}, clock_interval_s=0.1)
    silent.set()
    wait_item(client.items, _is(LinkDisconnected), 10.0)
    silent.clear()
    client.reconnect_now()
    assert client.wait_ready(5.0)


def test_reconnect_now_on_a_ready_link_has_no_effect(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    client = make_client(sim, **{**FAST, "reconnect_s": 30.0}, clock_interval_s=None)
    drain(client.items)
    client.reconnect_now()
    time.sleep(0.3)  # three steps of the reader
    assert drain(client.items) == [] and client.wait_ready(0.0) and sim.connections == 1
    # It also does not shorten the wait after a later "no answer".
    silent.set()
    _fail_measurements(client, 2)
    wait_item(client.items, _is(LinkDisconnected))
    time.sleep(0.3)
    assert not client.connected and sim.connections == 1


def test_reconnect_now_with_force_opens_a_ready_link_again(
    sim: SimServer, make_client: ClientFactory
) -> None:
    client = make_client(sim, **{**FAST, "reconnect_s": 30.0}, clock_interval_s=None)
    drain(client.items)
    old = client.relation
    sim.faults.drop_filter = lambda kind, line: '"req":' in line and "settings" in line
    failed: list[BaseException] = []

    def get() -> None:
        try:
            client.request("get", timeout=20.0)  # its ack is lost: the request waits
        except LinkNotConnected as exc:
            failed.append(exc)

    waiting = threading.Thread(target=get)
    waiting.start()
    deadline = time.monotonic() + 5.0
    while not client._pending and time.monotonic() < deadline:
        time.sleep(0.005)
    client.reconnect_now(force=True)
    items = _until(client.items, LinkReady)
    waiting.join(5.0)
    assert len(failed) == 1 and ON_REQUEST in str(failed[0])
    events = [i for i in items if isinstance(i, LinkDisconnected | LinkConnected | LinkReady)]
    assert [type(i) for i in events] == [LinkDisconnected, LinkConnected, LinkReady]
    assert events[0].reason == ON_REQUEST and not events[0].no_answer
    assert client.relation != old and sim.connections == 2
    # One request is one new connection.
    time.sleep(0.3)
    assert client.wait_ready(0.0) and sim.connections == 2


def test_reconnect_now_with_force_does_not_open_a_released_port(
    sim: SimServer, make_client: ClientFactory
) -> None:
    client = make_client(sim, **FAST, clock_interval_s=None)
    client.release_port()
    client.reconnect_now(force=True)  # possibly before the reader closed the port
    items = _until(client.items, LinkReleased)
    assert ON_REQUEST not in [i.reason for i in items if isinstance(i, LinkDisconnected)]
    client.reconnect_now(force=True)
    time.sleep(0.4)
    assert drain(client.items) == [] and not client.connected and sim.connections == 1
    client.resume_port()
    assert client.wait_ready(5.0) and sim.connections == 2


def test_reconnect_now_at_each_moment_of_the_handshake(
    sim: SimServer, make_client: ClientFactory
) -> None:
    """Many requests at random times: the events stay in sequence, each connection has one
    ``LinkReady`` at most, and the link is ready at the end."""
    client = make_client(sim, ready=False, **FAST, clock_interval_s=0.02)
    rng = random.Random(426)
    for _ in range(150):
        client.reconnect_now()
        time.sleep(rng.uniform(0.0, 0.01))
    assert client.wait_ready(10.0)
    client.reconnect_now()
    assert client.request("get").ok
    state = "closed"
    for item in drain(client.items):
        if isinstance(item, LinkConnected):
            assert state == "closed"
            state = "open"
        elif isinstance(item, LinkReady):
            assert state == "open"
            state = "ready"
        elif isinstance(item, LinkDisconnected):
            assert state == "open", "a request closed a ready link"
            state = "closed"
    assert state == "ready"


# --- The detection off, release and stop --------------------------------------------------------


def test_without_the_detection_the_link_stays_open(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    client = make_client(sim, **FAST, clock_interval_s=None, silent_after=None)
    silent.set()
    drain(client.items)
    _fail_measurements(client, 5)
    assert client.connected and client.wait_ready(0.0) and sim.connections == 1


def test_silent_after_must_be_1_or_more() -> None:
    with pytest.raises(ValueError, match="silent_after"):
        LinkClient(TcpTransport("127.0.0.1", 1), silent_after=0)


@pytest.mark.parametrize("closed", [False, True])
def test_release_and_stop_in_the_silent_period_do_not_hang(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory, closed: bool
) -> None:
    """``closed``: the client closed the port already and waits 30 s for the next open."""
    client = make_client(sim, **{**FAST, "reconnect_s": 30.0}, clock_interval_s=0.1)
    silent.set()
    wait_item(client.items, _is(LinkDisconnected if closed else LinkProblem), 10.0)
    t0 = time.monotonic()
    client.release_port()
    items = _until(client.items, LinkReleased, 3.0)
    assert not client.transport.is_open
    assert not any(i.no_answer for i in items if isinstance(i, LinkDisconnected))
    time.sleep(0.3)
    assert drain(client.items) == []  # a released port stays closed
    client.resume_port()
    wait_item(client.items, _is(LinkConnected), 3.0)
    client.stop()
    assert time.monotonic() - t0 < 5.0
    assert not client._reader.is_alive() and not client._worker.is_alive()


def test_an_open_that_fails_after_no_answer_is_tried_again(
    sim: SimServer, silent: threading.Event, make_client: ClientFactory
) -> None:
    client = make_client(sim, **FAST, clock_interval_s=0.1)
    real_open, failed = client.transport.open, threading.Event()

    def fail_once() -> None:
        if not failed.is_set():
            failed.set()
            raise TransportError("access denied (test)")
        real_open()

    client.transport.open = fail_once  # type: ignore[method-assign]
    silent.set()
    wait_item(client.items, _is(LinkDisconnected), 10.0)
    silent.clear()
    assert client.wait_ready(10.0) and failed.is_set()


# --- reconnect_now(): from the request on, the old connection is closed for each line -----------


class _SlowReader(TcpTransport):
    """``read_line`` waits while ``hold`` is set: the reader is late for a request."""

    def __init__(self, port: int) -> None:
        super().__init__("127.0.0.1", port)
        self.hold = threading.Event()
        self.held = threading.Event()

    def read_line(self, timeout: float) -> str | None:
        while self.hold.is_set():
            self.held.set()
            time.sleep(0.002)
        return super().read_line(timeout)


@pytest.mark.parametrize("force", [True, False])
def test_no_line_goes_to_the_old_connection_after_the_request(sim: SimServer, force: bool) -> None:
    """The review of issue #426, Core 1: an arm command after the request must not reach the
    controller just before the port closes."""
    transport = _SlowReader(sim.port)
    client = LinkClient(transport, **FAST, clock_interval_s=None)
    if not force:
        sim.faults.drop_filter = lambda kind, line: kind == "ack"  # the link is not ready
    client.start()
    try:
        if force:
            assert client.wait_ready(5.0)
        else:
            wait_item(client.items, _is(LinkProblem))
        transport.hold.set()
        assert transport.held.wait(5.0)  # the reader cannot close the port now
        client.reconnect_now(force=force)
        assert client.connected and not client.wait_ready(0)
        with pytest.raises(NotConnectedNotSent):
            client.request("ready 60")
        with pytest.raises(NotConnectedNotSent):
            client.send_console("status")
        time.sleep(0.05)
        lines = sim.controller.lines_received
        assert not [line for line in lines if "ready" in line or "status" in line]
        assert not sim.controller.armed
        sim.faults.drop_filter = None
        transport.hold.clear()
        assert client.wait_ready(5.0)
        assert client.request("get").ok and sim.connections == 2
    finally:
        transport.hold.clear()
        client.stop()


def test_a_write_on_its_way_ends_before_the_request_returns(sim: SimServer) -> None:
    writing, go_on = threading.Event(), threading.Event()

    class Slow(TcpTransport):
        def _write_bytes(self, data: bytes) -> None:
            if b"status" in data:
                writing.set()
                go_on.wait(5.0)
            super()._write_bytes(data)

    client = LinkClient(Slow("127.0.0.1", sim.port), **FAST, clock_interval_s=None)
    client.start()
    try:
        assert client.wait_ready(5.0)
        writer = threading.Thread(target=client.send_console, args=("status",))
        writer.start()
        assert writing.wait(5.0)
        asked = threading.Thread(target=client.reconnect_now, kwargs={"force": True})
        asked.start()
        asked.join(0.2)
        assert asked.is_alive() and client.connected  # it waits for the write
        go_on.set()
        asked.join(5.0)
        writer.join(5.0)
        assert not asked.is_alive() and not writer.is_alive()
    finally:
        go_on.set()
        client.stop()


def test_a_request_at_the_end_of_the_handshake(sim: SimServer) -> None:
    """Without ``force``. Just before the link becomes ready: the connection closes and never
    becomes ready. Just after it: no effect."""
    client = LinkClient(TcpTransport("127.0.0.1", sim.port), **FAST, clock_interval_s=None)
    set_ready = client._set_ready
    done = threading.Event()

    def request_around(conn_id: int, relation: Any) -> None:
        if conn_id == 1:
            client.reconnect_now()
        set_ready(conn_id, relation)
        if conn_id == 1:
            assert not client.wait_ready(0)
        else:
            client.reconnect_now()
            done.set()

    client._set_ready = request_around  # type: ignore[method-assign]
    client.start()
    try:
        assert done.wait(5.0)
        time.sleep(0.3)  # three steps of the reader
        assert client.wait_ready(0) and sim.connections == 2
    finally:
        client.stop()
    events = [
        type(i)
        for i in drain(client.items)
        if isinstance(i, LinkConnected | LinkReady | LinkDisconnected)
    ]
    assert events[:4] == [LinkConnected, LinkDisconnected, LinkConnected, LinkReady]
    assert events[4:] == [LinkDisconnected]  # the end of the test


def test_a_measurement_stops_at_a_write_that_times_out(sim: SimServer) -> None:
    """Each more try would wait for the time-out of the write."""
    transport = _Stalled("127.0.0.1", sim.port)
    client = LinkClient(transport, **{**FAST, "clock_tries": 8}, clock_interval_s=None)
    client.start()
    try:
        assert client.wait_ready(5.0)
        writes: list[bytes] = []
        write = transport._write_bytes

        def counted(data: bytes) -> None:
            writes.append(data)
            write(data)

        transport._write_bytes = counted  # type: ignore[method-assign]
        transport.stalled = True
        with pytest.raises(NoClockAck, match="in 1 try "):
            client.measure_clock()
        assert len(writes) == 1
    finally:
        client.stop()


def test_a_restart_of_the_controller_starts_the_count_again(
    sim: SimServer, make_client: ClientFactory
) -> None:
    """The ``hello`` record of the restart is an answer. Only the acks are lost here."""
    client = make_client(sim, **FAST, clock_interval_s=None)
    drain(client.items)
    sim.faults.drop_filter = lambda kind, line: kind == "ack"
    _fail_measurements(client, 1)
    sim.restart()
    # The client measures after the restart: this is the first failure after the answer.
    items = _until(client.items, LinkProblem)
    assert _count(items, ControllerRestart) == 1 and _count(items, LinkDisconnected) == 0
    time.sleep(0.3)  # three steps of the reader
    assert client.connected and sim.connections == 1
    _fail_measurements(client, 1)  # the second failure, one after the other
    assert wait_item(client.items, _is(LinkDisconnected)).no_answer
