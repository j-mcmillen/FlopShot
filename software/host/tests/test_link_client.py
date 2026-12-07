"""The link client against the simulated controller over TCP loopback."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from conftest import ClientFactory, drain, record_of, wait_item

from flopshot.link.client import (
    FAST_ACK_S,
    RECONNECT_S,
    SLOW_ACK_S,
    TIMEOUT_MARGIN_S,
    ClockMeasured,
    ControllerRestart,
    LineReceived,
    LinkClient,
    LinkConnected,
    LinkDisconnected,
    LinkNotConnected,
    LinkReady,
    LinkRefused,
    ProtocolVersionError,
    RequestTimeout,
    ack_timeout,
)
from flopshot.link.clock import AppClock
from flopshot.link.linklog import LinkLog, read_link_log
from flopshot.link.protocol import (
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
from flopshot.link.transport import TcpTransport
from flopshot.sim import ReplayServer, SimServer
from flopshot.sim.controller import BOOT_START_US


def test_ack_timeouts_follow_section_7_1() -> None:
    assert RECONNECT_S == 2.0
    for cmd in ("flash 3 12 1000", "flashtest", "hold", "selftest 4", "radar restart"):
        assert ack_timeout(cmd) == SLOW_ACK_S + TIMEOUT_MARGIN_S
    for cmd in ("clock", "dump 10", "ready 300", "radar", "get", "set flash_count 4"):
        assert ack_timeout(cmd) == FAST_ACK_S + TIMEOUT_MARGIN_S
    assert ack_timeout("hold", margin_s=0.0) == 1.0


def test_handshake_hello_and_clock_relation(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    assert client.hello is not None and client.hello.proto == 2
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


def test_ack_matching_with_concurrent_requests(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    results: dict[int, tuple[str, int]] = {}

    def worker(k: int) -> None:
        reply = client.request(f"get {['flash_count', 'lockout_ms', 'mic_wait_ms'][k % 3]}")
        results[k] = (reply.text, reply.ack.req)

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 12
    assert len({req for _, req in results.values()}) == 12  # all request numbers differ
    for k, (text, _) in results.items():
        assert text.startswith(["flash_count = 3", "lockout_ms = 500", "mic_wait_ms = 50"][k % 3])


def test_refused_command_returns_ok_false(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    reply = client.request("trig")
    assert reply.ok is False and reply.text == "Refused: the sequencer is not in READY."
    assert reply.ack.cmd == "trig" and reply.rtt_ns > 0


def test_request_timeout_and_late_ack(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim)
    drain(client.items)
    sim.faults.ack_delay_s["get"] = 0.8
    t0 = time.monotonic()
    with pytest.raises(RequestTimeout):
        client.request("get")
    assert 0.45 <= time.monotonic() - t0 < 0.75  # 100 ms + 400 ms margin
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
    # Windows takes approximately 2 s to refuse a connection to a closed loopback port; Linux refuses
    # at once. Wait for the first refusal instead of a fixed time.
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
    sim.faults.rate_bytes_per_s = 1_000_000  # so that the dump takes some time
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
