"""flopshot-link-check against the simulated controller."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from flopshot.link import check
from flopshot.link.linklog import read_link_log
from flopshot.link.protocol import KNOWN_PROTOCOLS
from flopshot.link.transport import TcpTransport
from flopshot.sim import ReplayServer, SimFaults, SimServer


def _run(server: SimServer | ReplayServer, tmp_path: Path, *extra: str) -> tuple[int, dict]:
    out = tmp_path / "result.json"
    code = check.main(
        [
            "--tcp",
            f"127.0.0.1:{server.port}",
            "--json",
            str(out),
            "--log",
            str(tmp_path / "link.log"),
            *extra,
        ]
    )
    return code, json.loads(out.read_text(encoding="utf-8"))


def _first_words(server: SimServer) -> set[str]:
    words = set()
    for line in server.controller.lines_received:
        text = line.split(" ", 1)[1] if line.startswith("@") else line
        words.add(text.split()[0])
    return words


def test_link_check_against_the_simulator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = SimServer(port=0, seed=11, faults=SimFaults(rate_bytes_per_s=4_000_000))
    server.start()
    try:
        time.sleep(1.5)  # radar history for the dump
        code, result = _run(server, tmp_path, "--clock-tries", "20", "--dump-seconds", "1")
    finally:
        server.close()
    assert code == 0, result["errors"]
    assert result["reset_check"]["verdict"] == "no reset"
    assert result["hello"]["boot"] == server.controller.boot
    c = result["clock"]
    assert c["tries"] == 20 and c["good"] == 20 and c["timeouts"] == 0
    assert 0 < c["rtt"]["min_ms"] <= c["rtt"]["median_ms"] <= c["rtt"]["max_ms"]
    assert set(c["relation"]["utc"]) == {"offset_us", "rtt_us", "measured_utc"}
    assert result["get"]["ok"] and result["get"]["settings"]["flash_count"] == 8
    d = result["dump"]
    assert d["complete"] is True and d["ack_ok"]
    assert d["radar_records_received"] == d["radar_records_expected"] == 107
    assert d["radar_records_missing"] == []
    assert d["radar_seconds"] == 1.0 and d["text_bytes"] > 107 * 3000
    assert d["throughput_bytes_per_s"] > 0 and d["radar_seconds_per_s"] > 0
    stop = d["stop_during_dump"]
    assert stop["ok"] is True and stop["ack_ms"] > 0 and stop["after_radar_records"] >= 53
    # Only safe commands reached the controller.
    assert _first_words(server) <= check.SAFE_COMMANDS
    rows = list(read_link_log(tmp_path / "link.log"))
    assert {r.direction for r in rows} == {"<", ">"}
    out = capsys.readouterr().out
    assert "Reset at port open: NO RESET" in out and "SIMULATED" in out and "Stop during" in out


def test_link_check_finds_a_reset_at_open(tmp_path: Path) -> None:
    server = SimServer(port=0, seed=12, restart_on_connect=True)
    server.start()
    try:
        code, result = _run(server, tmp_path, "--clock-tries", "5", "--no-dump")
    finally:
        server.close()
    rc = result["reset_check"]
    assert rc["verdict"] == "reset"
    assert rc["first_open"]["spontaneous_hello"] is not None
    assert rc["first_open"]["hello"]["boot"] != rc["second_open"]["hello"]["boot"]
    assert code == 0 and "dump" not in result


def test_link_check_reports_protocol_1(tmp_path: Path) -> None:
    log = tmp_path / "proto1.log"
    log.write_text(
        "".join(
            f'2026-12-20T19:30:{5 + k:02d}.000000Z\t<\t@{{"t":"hello","fw":"0.3.0","proto":1}}\n'
            for k in range(20)
        ),
        encoding="utf-8",
    )
    replay = ReplayServer(log, port=0, speed=4.0)
    replay.start()
    try:
        code, result = _run(replay, tmp_path, "--no-reset-check")
    finally:
        replay.close()
    assert code == 2
    assert result["hello"]["proto"] == 1
    assert "protocol 1" in result["errors"][0]


def test_link_check_reports_a_later_protocol(tmp_path: Path) -> None:
    """The tool has no upper limit: it reports a firmware that the app refuses (issue #429)."""
    server = SimServer(port=0, seed=13)
    server.controller.proto = max(KNOWN_PROTOCOLS) + 1  # only the number in the hello is later
    server.start()
    try:
        code, result = _run(server, tmp_path, "--clock-tries", "2", "--no-dump")
    finally:
        server.close()
    assert code == 0, result["errors"]
    assert result["hello"]["proto"] == max(KNOWN_PROTOCOLS) + 1 and result["get"]["ok"]


def test_link_check_no_controller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    server = SimServer(port=0)
    port = server.port
    server.close()
    wait = check.LinkClient.wait_ready
    monkeypatch.setattr(check.LinkClient, "wait_ready", lambda self, timeout: wait(self, 1.0))
    args = check.build_parser().parse_args(
        ["--tcp", f"127.0.0.1:{port}", "--no-reset-check", "--log", str(tmp_path / "l.log")]
    )
    result, code = check.run_check(args)
    assert code == 1 and result["errors"][0].startswith("cannot open the port")


def test_the_transport_refuses_an_unsafe_line_from_the_client(sim: SimServer) -> None:
    """Every line to the port goes through check_line, also the lines of the link client."""
    args = check.build_parser().parse_args(["--tcp", f"127.0.0.1:{sim.port}"])
    transport = check._factory(args)()
    assert isinstance(transport, check.SafeTransport)
    client = check.LinkClient(transport, clock_interval_s=None)
    client.start()
    try:
        assert client.wait_ready(5.0)  # the client's own info and clock passed the check
        for command in ("ready 60", "trig", "set flash_count 4", "flash 1"):
            with pytest.raises(check.UnsafeCommand):
                client.request(command)
        with pytest.raises(check.UnsafeCommand):
            client.send_console("ready 60")
        assert client.request("get").ok  # the link continues
    finally:
        client.stop()
    assert _first_words(sim) <= check.SAFE_COMMANDS
    assert {"info", "clock", "get"} <= _first_words(sim)


def test_check_line() -> None:
    for line in ("info", "@1 clock", "@999999 dump 10", "@7 get flash_count", "stop"):
        assert check.check_line(line) == line
    for line in ("@1 ready 60", "@x clock", "@0 clock", "ready", "info\nready 60", "@1", ""):
        with pytest.raises(check.UnsafeCommand):
            check.check_line(line)
    inner = SafeTransportProbe()
    safe = check.SafeTransport(inner)
    safe._write_bytes(b"@1 clock\n")
    with pytest.raises(check.UnsafeCommand):
        safe._write_bytes(b"@2 get\n@3 trig\n")
    assert inner.sent == [b"@1 clock\n"]


class SafeTransportProbe(TcpTransport):
    """Records the bytes that pass the SafeTransport."""

    def __init__(self) -> None:
        super().__init__("127.0.0.1", 1)
        self.sent: list[bytes] = []

    def _write_bytes(self, data: bytes) -> None:
        self.sent.append(data)


def test_default_file_names_have_one_stamp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sim: SimServer
) -> None:
    monkeypatch.chdir(tmp_path)
    stamps = iter(["20261207_101010", "20261207_101011"])  # the clock moves on
    monkeypatch.setattr(check, "_stamp", lambda: next(stamps))
    code = check.main(["--tcp", f"127.0.0.1:{sim.port}", "--no-dump", "--no-reset-check"])
    assert code == 0
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["link-check_20261207_101010.json", "link-check_20261207_101010.log"]


def test_serial_buffer_is_in_the_result() -> None:
    serial = check.SafeTransport(check.SerialTransport("COM9"))
    serial.inner.buffer_size_set, serial.inner.buffer_size_error = False, "refused"
    assert check._serial_buffer(serial) == {
        "requested_rx_bytes": 1 << 20,
        "requested_tx_bytes": 1 << 16,
        "set": False,
        "error": "refused",
    }
    assert check._serial_buffer(check.SafeTransport(TcpTransport("127.0.0.1", 1))) is None
    text = check.summary(
        {
            "target": "COM9",
            "dtr": 0,
            "rts": 0,
            "serial_buffer": check._serial_buffer(serial),
            "errors": [],
            "link_log": "x.log",
        }
    )
    assert "Driver receive buffer 1048576 bytes: FAILED (refused)" in text


def test_only_safe_commands() -> None:
    for cmd in ("info", "clock", "get", "get flash_count", "dump 10", "stop"):
        assert check.assert_safe(cmd) == cmd
    for cmd in (
        "ready 60",
        "arm",
        "flash 1",
        "trig",
        "hold",
        "flashtest",
        "selftest",
        "set x 1",
        "",
    ):
        with pytest.raises(check.UnsafeCommand):
            check.assert_safe(cmd)
