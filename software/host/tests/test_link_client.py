"""The link client against the simulated controller over TCP loopback."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import pytest
from conftest import ClientFactory
from helpers import drain, record_of, wait_item

from flopshot.link.client import (
    CLOCK_INTERVAL_S,
    CLOCK_TRIES,
    RECONNECT_S,
    SLOW_ACK_S,
    ClockMeasured,
    ControllerRestart,
    LineReceived,
    LinkClient,
    LinkConnected,
    LinkDisconnected,
    LinkNotConnected,
    LinkProblem,
    LinkReady,
    LinkRefused,
    ProtocolVersionError,
    RequestTimeout,
    ack_timeout,
)
from flopshot.link.clock import AppClock
from flopshot.link.linklog import LinkLog, read_link_log
from flopshot.link.protocol import (
    REQUEST_MAX,
    Ack,
    Dump,
    DumpEnd,
    DumpRadar,
    Hello,
    ParseError,
    Radar,
    Shot,
    ShotEnd,
)
from flopshot.link.transport import TcpTransport, TransportError
from flopshot.sim import ReplayServer, SimServer, controller
from flopshot.sim import settings as cfg
from flopshot.sim.controller import BOOT_START_US


def test_ack_timeouts_follow_section_7_1() -> None:
    assert RECONNECT_S == 2.0
    # The numbers of the table, exact: a text shows them (review of #491, findings 5 and 8).
    for cmd in ("flash 3 12 1000", "flashtest", "hold", "selftest 4", "radar restart"):
        assert ack_timeout(cmd) == 2.7
    for cmd in ("clock", "dump 10", "calframes 8", "radar", "get", "set flash_count 4"):
        assert ack_timeout(cmd) == 1.7
    assert ack_timeout("set watch_hz 19") == 4.2
    assert ack_timeout("hold", margin_s=0.0) == SLOW_ACK_S


def test_handshake_hello_and_clock_relation(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    assert client.hello is not None and client.hello.proto == controller.PROTO
    assert client.boot == sim.controller.boot
    rel = client.relation
    assert rel is not None and rel.good == 8 and rel.tries == 8
    # The simulator clock is perf_counter based too, so the true offset is known exactly.
    true_offset_ns = sim.controller.clock._base_ns - BOOT_START_US * 1000
    assert abs(rel.offset_ns - true_offset_ns) <= rel.rtt_ns // 2 + 2_000
    items = drain(client.items)
    kinds = [type(i) for i in items]
    assert kinds.index(LinkConnected) < kinds.index(ClockMeasured) < kinds.index(LinkReady)
    assert sim.controller.lines_received[0] == "info"  # plain console command: works in proto 1


#: The limit of a wait that protects the test against a block. It is not a limit for the speed:
#: a test that passes does not wait for it.
BLOCK_S = 30.0


def _join_all(threads: list[threading.Thread], errors: list[str]) -> None:
    """Wait for all the threads, with one common limit. It is a little longer than the time-out
    of the requests (``BLOCK_S``): a request that gets no ack then gives its own error."""
    deadline = time.monotonic() + BLOCK_S + 5.0
    for t in threads:
        t.join(max(0.0, deadline - time.monotonic()))
    alive = [t.name for t in threads if t.is_alive()]
    assert alive == [], f"these requests did not end: {alive}; errors: {errors}"


def test_ack_matching_with_concurrent_requests(sim: SimServer, make_client: ClientFactory) -> None:
    """12 threads wait for their acks at the same time. Each one gets the ack of its own request,
    also when the acks come late and in the opposite sequence.

    The simulated controller keeps the acks until all 12 requests are there, thus the test does
    not depend on the speed of the computer. The time-out of a request in normal use is
    examined in ``test_ack_timeouts_follow_section_7_1`` and ``test_request_timeout_and_late_ack``.
    (With that time-out of 0.5 s, this test failed when the test process got no processor time
    for longer than 0.5 s during the requests: issue #293.)"""
    client = make_client(sim)
    names = list(sim.controller.settings)[:12]
    assert len(names) == 12
    values = {name: sim.controller.settings[name] for name in names}
    first_line = len(sim.controller.lines_received)
    held: list[str] = []
    all_held = threading.Event()

    def hold(kind: str, line: str) -> bool:
        """Keep the ack of each ``set`` (the simulated controller does not send it now)."""
        if kind != "ack" or '"cmd":"set"' not in line:
            return False
        held.append(line)
        if len(held) == len(names):
            all_held.set()
        return True

    results: dict[str, tuple[str, int]] = {}
    errors: list[str] = []

    def worker(name: str) -> None:
        try:
            reply = client.request(f"set {name} {values[name]}", timeout=BLOCK_S)
            results[name] = (reply.text, reply.ack.req)
        except Exception as exc:
            errors.append(f"get {name}: {type(exc).__name__}: {exc}")

    sim.faults.drop_filter = hold
    threads = [
        threading.Thread(target=worker, args=(name,), name=f"get {name}", daemon=True)
        for name in names
    ]
    for t in threads:
        t.start()
    assert all_held.wait(BLOCK_S), f"{len(held)} of 12 requests arrived; errors: {errors}"
    assert results == {} and errors == []  # all 12 requests wait for their acks now
    sim.faults.drop_filter = None
    for line in reversed(held):
        sim.output.send(line, "ack")
    _join_all(threads, errors)
    assert errors == []
    assert sorted(results) == sorted(names)
    # The number of each request, from the line that the controller received:
    # "@<n> set <name> <value>".
    lines = [line.split() for line in sim.controller.lines_received[first_line:]]
    numbers = {w[2]: int(w[0].removeprefix("@")) for w in lines if w[1:2] == ["set"]}
    assert len(set(numbers.values())) == 12  # all request numbers differ
    for name, (text, req) in results.items():
        assert text.startswith(cfg.SPEC_BY_NAME[name].table_line(values[name]))
        assert req == numbers[name]


def test_request_numbers_differ_while_acks_come_at_once(
    sim: SimServer, make_client: ClientFactory
) -> None:
    """12 threads send 5 requests each and the simulated controller answers at once: all 60
    request numbers differ, and each reply is the reply to its own request.

    In the test above, all requests wait at the same time, and the client never gives the number
    of a waiting request to a new one. Here the acks come while other threads take their numbers.
    Thus a number that is used again after its ack is found also."""
    client = make_client(sim)
    names = list(sim.controller.settings)[:12]
    values = {name: sim.controller.settings[name] for name in names}
    count = 5
    first_line = len(sim.controller.lines_received)
    start = threading.Barrier(len(names))
    replies: list[tuple[int, str, str]] = []  # request number, setting, text of the reply
    errors: list[str] = []

    def worker(first: int) -> None:
        name = ""
        try:
            start.wait(BLOCK_S)
            for i in range(count):
                name = names[(first + i) % len(names)]
                threading.current_thread().name = f"get {name} (thread {first}, request {i})"
                reply = client.request(f"set {name} {values[name]}", timeout=BLOCK_S)
                replies.append((reply.ack.req, name, reply.text))
        except Exception as exc:
            errors.append(f"thread {first}, get {name}: {type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=worker, args=(n,), daemon=True) for n in range(len(names))]
    for t in threads:
        t.start()
    _join_all(threads, errors)
    assert errors == []
    # The requests, from the lines that the controller received: "@<n> set <name> <value>".
    lines = [line.split() for line in sim.controller.lines_received[first_line:]]
    sent = [(int(w[0].removeprefix("@")), w[2]) for w in lines if w[1:2] == ["set"]]
    assert len(sent) == len(names) * count
    numbers = [number for number, _ in sent]
    again = sorted({n for n in numbers if numbers.count(n) > 1})
    assert again == [], f"these request numbers were used more than one time: {again}"
    assert sorted((req, name) for req, name, _ in replies) == sorted(sent)
    for _, name, text in replies:
        assert text.startswith(cfg.SPEC_BY_NAME[name].table_line(values[name]))


def test_refused_command_returns_ok_false(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    reply = client.request("trig")
    assert reply.ok is False and reply.text.startswith("Refused: The sequencer is IDLE.")
    assert reply.ack.cmd == "trig" and reply.rtt_ns > 0


def test_request_timeout_and_late_ack(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    drain(client.items)
    sim.faults.ack_delay_s["get"] = 2.2
    t0 = time.monotonic()
    with pytest.raises(RequestTimeout, match=r"^no ack for 'get' \(request \d+\) in 1\.7 s$"):
        client.request("get")
    assert 1.65 <= time.monotonic() - t0 < 2.7  # 1.3 s + 400 ms margin; slow CI above
    # The late ack arrives later. It goes on the queue as a normal record, without error.
    late = wait_item(client.items, record_of(Ack), timeout=3.0)
    assert late.item.cmd == "get"
    sim.faults.ack_delay_s.clear()
    assert client.request("get").ok


def test_lost_ack_gives_timeout(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    sim.faults.drop_filter = lambda kind, line: kind == "ack" and '"cmd":"get"' in line
    with pytest.raises(RequestTimeout):
        client.request("get", timeout=0.3)
    sim.faults.drop_filter = None
    assert client.request("clock").ack.now_us is not None


def test_measure_clock_again_and_periodic(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim, clock_interval_s=0.3)
    first = client.relation
    assert first is not None
    item = wait_item(client.items, lambda i: isinstance(i, ClockMeasured) and i.relation != first)
    assert item.relation.measured_ns > first.measured_ns
    rel = client.measure_clock(tries=3)
    assert rel.tries == 3 and client.relation == rel


def test_restart_on_the_same_connection(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    old_boot = client.boot
    drain(client.items)
    sim.restart(disconnect=False)
    ev = wait_item(client.items, lambda i: isinstance(i, ControllerRestart))
    assert ev.old_boot == old_boot and ev.new_boot == sim.controller.boot != old_boot
    assert ev.restarts == 1 and client.restarts == 1
    assert ev.hello.now_us is not None and ev.hello.now_us < BOOT_START_US + 500_000
    measured = wait_item(client.items, lambda i: isinstance(i, ClockMeasured))
    assert measured.relation.boot == sim.controller.boot
    assert measured.relation.generation == 1


def test_restart_with_disconnect_and_reconnect(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    drain(client.items)
    sim.restart(disconnect=True)
    wait_item(client.items, lambda i: isinstance(i, LinkDisconnected))
    wait_item(client.items, lambda i: isinstance(i, LinkConnected), timeout=5)
    ev = wait_item(client.items, lambda i: isinstance(i, ControllerRestart))
    assert ev.new_boot == sim.controller.boot
    wait_item(client.items, lambda i: isinstance(i, LinkReady))
    assert client.relation is not None and client.relation.boot == sim.controller.boot


def test_disconnect_fails_waiting_request(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    sim.faults.ack_delay_s["get"] = 1.0
    timer = threading.Timer(0.1, sim.disconnect)
    timer.start()
    with pytest.raises(LinkNotConnected):
        client.request("get", timeout=3.0)
    timer.join()
    sim.faults.ack_delay_s.clear()


def test_reconnect_every_interval_until_the_port_is_back(make_client: ClientFactory) -> None:
    server = SimServer(port=0, seed=3)
    port = server.port
    server.close()  # nothing listens on the port now
    client = make_client(server, ready=False, reconnect_s=0.3)
    # Windows takes approximately 2 s to refuse a connection to a closed loopback port; Linux
    # refuses at once. Wait for the first refusal instead of a fixed time.
    deadline = time.monotonic() + 8.0
    while client.last_open_error is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not client.connected and client.last_open_error is not None
    with pytest.raises(LinkNotConnected):
        client.request("clock")
    again = SimServer(port=port, seed=4)
    again.start()
    try:
        assert client.wait_ready(10.0)  # Windows can take 2 s to refuse a loopback connect
        assert client.boot == again.controller.boot
    finally:
        client.stop()
        again.close()


def test_shot_and_dump_lines_interleave(sim: SimServer, make_client: ClientFactory) -> None:
    # A slow link, so that the dump (approx. 330 kB) takes approx. 1 s: the shot records
    # (from approx. 130 ms after the trigger) must come before its end.
    sim.faults.rate_bytes_per_s = 330_000
    client = make_client(sim)
    assert client.request("ready 60").ok
    time.sleep(1.2)  # some radar history for the dump
    reply = client.request("dump 1")
    assert reply.ok
    assert sim.controller.inject_shot("radar")
    order: list[str] = []
    end = None
    while end is None or "shot_end" not in order:
        item = wait_item(client.items, lambda i: isinstance(i, LineReceived))
        rec = item.item
        if isinstance(rec, Dump):
            assert rec.req == reply.ack.req
        if isinstance(rec, DumpRadar | Radar | Shot | ShotEnd | Dump | DumpEnd):
            order.append(rec.t)
        if isinstance(rec, DumpEnd):
            end = rec
    assert end.complete is True and end.radar_chunks == 107  # 48000 / 450, rounded up
    first_dump = order.index("dump")
    assert order.index("shot") > first_dump  # the shot came during the dump
    assert order.index("shot") < len(order) - 1 - order[::-1].index("dump_radar")
    assert client.request("stop").ok


def test_lost_and_broken_lines(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    sim.faults.drop_nth["radar"] = {3}
    sim.faults.corrupt_nth["radar"] = {5}
    assert client.request("ready 60").ok
    assert client.request("trig").ok
    errors, radar = [], []
    while True:
        item = wait_item(client.items, lambda i: isinstance(i, LineReceived))
        if isinstance(item.item, ParseError):
            errors.append(item.item)
        elif isinstance(item.item, Radar):
            radar.append(item.item.seq)
        elif isinstance(item.item, ShotEnd):
            assert item.item.chunks == 16
            break
    assert len(errors) == 1 and radar == [0, 1, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
    assert client.request("stop").ok  # the reader continues


def test_link_log_written_in_both_directions(sim: SimServer, tmp_path: Path) -> None:
    clock = AppClock()
    path = tmp_path / "link.log"
    with LinkLog(path, clock) as log:
        client = LinkClient(TcpTransport("127.0.0.1", sim.port), clock=clock, link_log=log)
        client.start()
        assert client.wait_ready(5.0)
        reply = client.request("get flash_count")
        client.stop()
    rows = list(read_link_log(path))
    assert rows[0].direction == ">" and rows[0].line == "info"
    sent = [r.line for r in rows if r.direction == ">"]
    assert f"@{reply.ack.req} get flash_count" in sent
    received = [r.line for r in rows if r.direction == "<"]
    assert any(line.startswith('@{"t":"hello"') for line in received)
    assert all(line for line in received)  # no empty lines
    assert [r.utc for r in rows] == sorted(r.utc for r in rows)


def _proto1_log(tmp_path: Path) -> Path:
    path = tmp_path / "proto1.log"
    path.write_text(
        "2026-12-20T19:30:05.000000Z\t<\tsome console text\n"
        '2026-12-20T19:30:05.300000Z\t<\t@{"t":"hello","fw":"0.3.0","proto":1}\n'
        '2026-12-20T19:30:06.300000Z\t<\t@{"t":"hello","fw":"0.3.0","proto":1}\n',
        encoding="utf-8",
    )
    return path


def test_protocol_1_is_refused(tmp_path: Path, make_client: ClientFactory) -> None:
    replay = ReplayServer(_proto1_log(tmp_path), port=0)
    replay.start()
    try:
        client = make_client(replay, ready=False)  # type: ignore[arg-type]
        ev = wait_item(client.items, lambda i: isinstance(i, LinkRefused))
        assert "protocol version 1" in ev.message and "Load the firmware again" in ev.message
        assert client.refused and not client.wait_ready(0.2)
        with pytest.raises(ProtocolVersionError):
            client.request("clock")
        time.sleep(0.6)
        assert replay.connections == 1  # no reconnect: the port stays free for the flash tool
        client.retry()
        deadline = time.monotonic() + 5
        while replay.connections < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert replay.connections == 2
    finally:
        replay.close()


def test_protocol_1_is_accepted_with_min_proto_1(
    tmp_path: Path, make_client: ClientFactory
) -> None:
    replay = ReplayServer(_proto1_log(tmp_path), port=0)
    replay.start()
    try:
        client = make_client(replay, min_proto=1)  # type: ignore[arg-type]
        assert client.hello is not None and client.hello.proto == 1
        assert client.relation is None
        with pytest.raises(ProtocolVersionError):
            client.request("clock")
    finally:
        replay.close()


def test_hello_tracks_boot_without_restart_on_info(
    sim: SimServer, make_client: ClientFactory
) -> None:
    client = make_client(sim)
    drain(client.items)
    client.send_console("info")
    wait_item(client.items, record_of(Hello))
    time.sleep(0.1)
    assert not any(isinstance(i, ControllerRestart) for i in drain(client.items))
    assert client.restarts == 0


def _count_clock_lines(sim: SimServer) -> int:
    return sum(1 for line in list(sim.controller.lines_received) if line.endswith(" clock"))


def test_default_clock_interval_is_10_s() -> None:
    assert CLOCK_INTERVAL_S == 10.0  # section 7.2 step 5, design section 5.1
    client = LinkClient(TcpTransport("127.0.0.1", 1))
    assert client._clock_interval_s == CLOCK_INTERVAL_S


def test_request_clock_update_always_measures(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim, clock_interval_s=None)
    previous = client.relation
    assert previous is not None
    before = _count_clock_lines(sim)
    for _ in range(3):
        drain(client.items)
        client.request_clock_update()  # the relation is new: the worker measures anyway
        item = wait_item(client.items, lambda i: isinstance(i, ClockMeasured))
        assert item.relation.measured_ns > previous.measured_ns
        assert client.relation == item.relation
        previous = item.relation
    assert _count_clock_lines(sim) - before == 3 * CLOCK_TRIES


def _accept_and_close_server() -> tuple[socket.socket, list[int]]:
    """A server that accepts each connection and closes it at once."""
    srv = socket.create_server(("127.0.0.1", 0))
    count = [0]

    def run() -> None:
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            count[0] += 1
            conn.close()

    threading.Thread(target=run, daemon=True).start()
    return srv, count


def test_wait_after_a_connection_that_drops_at_once() -> None:
    srv, count = _accept_and_close_server()
    client = LinkClient(TcpTransport("127.0.0.1", srv.getsockname()[1]), reconnect_s=0.5)
    client.start()
    try:
        wait_item(client.items, lambda i: isinstance(i, LinkDisconnected))
        assert not client.wait_ready(0.1)
        with pytest.raises(LinkNotConnected):
            client.request("clock")
        time.sleep(1.6)  # the observation window: approx. 3 more opens at 0.5 s
    finally:
        client.stop()
        srv.close()
    # Without the wait it was thousands of connections in 2 s.
    assert 2 <= count[0] <= 8, count[0]
    items = drain(client.items)
    assert len(items) < 50
    assert not any(isinstance(i, LinkReady) for i in items)


def test_two_clients_on_one_simulator_do_not_loop(sim: SimServer) -> None:
    """Each new connection to the simulator closes the old one (as a serial port has one
    user). Two clients then take the port in turn, each reconnect_s, not in a tight loop."""
    a = LinkClient(TcpTransport("127.0.0.1", sim.port), reconnect_s=0.5)
    b = LinkClient(TcpTransport("127.0.0.1", sim.port), reconnect_s=0.5)
    a.start()
    try:
        assert a.wait_ready(5.0)
        start = sim.connections
        b.start()
        time.sleep(2.0)
    finally:
        a.stop()
        b.stop()
    assert 1 <= sim.connections - start <= 12, sim.connections - start
    assert a.items.qsize() < 2000 and b.items.qsize() < 2000


def test_handshake_retried_after_a_restart_during_its_clock_measurement(
    sim: SimServer, make_client: ClientFactory
) -> None:
    sim.faults.ack_delay_s["clock"] = 0.08  # a slow measurement: 8 x 80 ms
    client = make_client(sim, ready=False, reconnect_s=0.3)
    deadline = time.monotonic() + 5.0
    while _count_clock_lines(sim) == 0 and time.monotonic() < deadline:
        time.sleep(0.005)
    sim.restart(disconnect=False)  # during the clock measurement of the handshake
    assert client.wait_ready(5.0)
    assert client.relation is not None and client.relation.boot == sim.controller.boot
    items = drain(client.items)
    texts = [i.text for i in items if isinstance(i, LinkProblem)]
    assert any("restarted during the clock measurement" in t for t in texts)
    assert sum(isinstance(i, LinkReady) for i in items) == 1


def test_handshake_retried_when_no_hello_arrives(
    sim: SimServer, make_client: ClientFactory
) -> None:
    block = threading.Event()
    block.set()
    sim.faults.drop_filter = lambda kind, line: block.is_set() and kind == "hello"
    client = make_client(sim, ready=False, reconnect_s=0.3, hello_timeout_s=0.1)
    problem = wait_item(client.items, lambda i: isinstance(i, LinkProblem))
    assert "no hello" in problem.text and not client.wait_ready(0.0)
    block.clear()  # the next handshake gets its hello
    assert client.wait_ready(5.0)
    assert client.connected and client.hello is not None
    assert sim.connections == 1  # the same connection: no reconnect was necessary


class _FailOnce(TcpTransport):
    """A transport whose read gives one unexpected exception (as a bug would)."""

    armed = False

    def read_line(self, timeout: float) -> str | None:
        if self.armed:
            self.armed = False
            raise RuntimeError("an unexpected error")
        return super().read_line(timeout)


def test_unexpected_reader_error_is_reported_and_the_link_continues(sim: SimServer) -> None:
    transport = _FailOnce("127.0.0.1", sim.port)
    client = LinkClient(transport, reconnect_s=0.2)
    client.start()
    try:
        assert client.wait_ready(5.0)
        drain(client.items)
        transport.armed = True
        problem = wait_item(client.items, lambda i: isinstance(i, LinkProblem))
        assert "RuntimeError" in problem.text
        wait_item(client.items, lambda i: isinstance(i, LinkDisconnected))
        wait_item(client.items, lambda i: isinstance(i, LinkReady))
        assert client._reader.is_alive() and client.request("clock").ok
    finally:
        client.stop()


def test_bad_host_name_is_an_open_error() -> None:
    client = LinkClient(TcpTransport("a" * 70 + ".example", 1), reconnect_s=0.2)
    client.start()
    try:
        deadline = time.monotonic() + 5.0
        while client.last_open_error is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert client.last_open_error is not None and client._reader.is_alive()
    finally:
        client.stop()
    with pytest.raises(TransportError):
        TcpTransport("a" * 70 + ".example", 1).open()


def test_request_numbers_wrap_after_the_maximum(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    with client._lock:
        client._last_number = REQUEST_MAX - 1
    assert client.request("clock").ack.req == REQUEST_MAX
    assert client.request("clock").ack.req == 1
    assert client.request("clock").ack.req == 2


def test_link_log_write_error_is_reported(sim: SimServer, tmp_path: Path) -> None:
    clock = AppClock()
    log = LinkLog(tmp_path / "link.log", clock)
    real_file = log._file

    class _Broken:
        def write(self, text: str) -> int:
            raise OSError(28, "No space left on device")

        def flush(self) -> None:
            pass

        def close(self) -> None:
            real_file.close()

    log._file = _Broken()  # type: ignore[assignment]
    client = LinkClient(TcpTransport("127.0.0.1", sim.port), clock=clock, link_log=log)
    client.start()
    try:
        assert client.wait_ready(5.0)
        problem = wait_item(client.items, lambda i: isinstance(i, LinkProblem))
        assert "link.log" in problem.text and "No space left" in problem.text
        assert client.request("get").ok  # the link continues
        time.sleep(0.2)
        assert not any(
            isinstance(i, LinkProblem) and "link.log" in i.text for i in drain(client.items)
        )  # reported one time only
    finally:
        client.stop()
        log.close()
