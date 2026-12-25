"""The simulated OpenGolfSim server of the tests (``ogs_server.py``): with a raw socket, and with
the real ``OpenGolfSimOutput``. No test uses the port of a real OpenGolfSim."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from ogs_server import (
    ECHO,
    NOT_JSON,
    REAL_PORT,
    SILENT,
    THREAD_NAME,
    UNABLE_TO_PARSE,
    Answer,
    SimOpenGolfSim,
    refusal,
)

from flopshot.output.opengolfsim import (
    DEFAULT_PORT,
    OpenGolfSimOutput,
    OpenGolfSimShot,
    SendKind,
    SendResult,
)

SHOT = OpenGolfSimShot(150.0, 12.5, -2.5, 2500.0, -3.2)
SHOT_LINE = json.dumps(SHOT.to_payload()).encode() + b"\n"
READY = b'{"type":"device","status":"ready"}\n'


@pytest.fixture
def ogs() -> Iterator[SimOpenGolfSim]:
    with SimOpenGolfSim() as server:
        yield server


class Client:
    """A raw client: it writes bytes and reads lines."""

    def __init__(self, server: SimOpenGolfSim) -> None:
        self.sock = socket.create_connection(server.address, timeout=5.0)
        self.stream = self.sock.makefile("rb")

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.stream.close()
        self.sock.close()

    def send(self, data: bytes) -> None:
        self.sock.sendall(data)

    def line(self) -> bytes:
        """The next line; ``b""`` when the server closed the connection."""
        try:
            return self.stream.readline()
        except ConnectionError:
            return b""


class Sender:
    """The real output with the results of its shots."""

    def __init__(self, server: SimOpenGolfSim, *, persistent: bool, **kwargs: Any) -> None:
        self.results: list[SendResult] = []
        self.events: list[dict[str, object]] = []
        self.got_event = threading.Event()
        self.output = OpenGolfSimOutput(
            server.host,
            server.port,
            persistent=persistent,
            on_shot_status=lambda token, result: self.results.append(result),
            on_event=self._event,
            **kwargs,
        )

    def _event(self, event: dict[str, object]) -> None:
        self.events.append(event)
        self.got_event.set()

    def __enter__(self) -> Sender:
        return self

    def __exit__(self, *exc: object) -> None:
        assert self.output.close(5.0)

    def shot(self) -> SendResult:
        self.output.submit(SHOT)
        assert self.output.flush(10.0)
        return self.results[-1]


# ---------------------------------------------------------------- the port and the threads


def test_the_port_of_the_real_program_is_refused() -> None:
    assert REAL_PORT == DEFAULT_PORT
    with pytest.raises(ValueError, match="real OpenGolfSim"):
        SimOpenGolfSim(REAL_PORT)


def test_a_real_port_from_the_system_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    class Fake:
        closed = False

        def getsockname(self) -> tuple[str, int]:
            return "127.0.0.1", REAL_PORT

        def close(self) -> None:
            self.closed = True

    fake = Fake()
    monkeypatch.setattr(SimOpenGolfSim, "_bind", staticmethod(lambda port: fake))
    with pytest.raises(RuntimeError, match="real OpenGolfSim"):
        SimOpenGolfSim()
    assert fake.closed


def test_the_close_ends_the_threads_and_the_connections() -> None:
    server = SimOpenGolfSim()
    with Client(server) as one, Client(server) as two:
        server.on_shot(ECHO.after(60.0))
        one.send(SHOT_LINE)
        server.wait_shots(1)
        server.wait_open(2)
        server.close()  # it does not wait for the answer that is late
        assert one.line() == two.line() == b""
    assert server.open_connections == 0 and not server.listening
    # The names of the threads of this server only: they ended before close() returned.
    assert not any(t.is_alive() for t in server._threads)
    assert not any(t.name == THREAD_NAME for t in threading.enumerate())
    server.close()  # no effect
    assert len(server.shots) == 1  # the messages stay
    with pytest.raises(RuntimeError, match="closed"):
        server.start()


def test_a_thread_that_does_not_end_is_an_error() -> None:
    server = SimOpenGolfSim()
    release = threading.Event()
    stuck = threading.Thread(target=release.wait, name="stuck", daemon=True)
    stuck.start()
    server._threads.append(stuck)
    try:
        with pytest.raises(RuntimeError, match="stuck"):
            server.close(timeout=0.05)
    finally:
        release.set()
    server.close()


# ---------------------------------------------------------------- the normal behaviour


def test_the_server_echoes_a_shot_without_the_unit_and_records_each_line(
    ogs: SimOpenGolfSim,
) -> None:
    before = time.monotonic()
    with Client(ogs) as one:
        one.send(READY)
        one.send(SHOT_LINE)
        echo = json.loads(one.line())  # the first answer: a device message gets none
        assert echo == {"type": "shot", "shot": SHOT.to_payload()["shot"]}
        with Client(ogs) as two:
            two.send(READY.replace(b"ready", b"busy"))
            ogs.wait_device("busy")
    assert ogs.lines == [READY, SHOT_LINE, READY.replace(b"ready", b"busy")]
    assert [m.connection for m in ogs.messages] == [1, 1, 2]
    times = [m.t for m in ogs.messages]
    assert times == sorted(times) and before <= times[0] <= times[-1] <= time.monotonic()
    assert ogs.device_statuses() == ["ready", "busy"]
    assert [m.data for m in ogs.shots] == [SHOT.to_payload()]
    ogs.wait_open(0)
    assert ogs.connections == 2
    ogs.clear()
    assert ogs.messages == [] and ogs.connections == 2


def test_a_line_in_more_than_one_part_is_one_line(ogs: SimOpenGolfSim) -> None:
    with Client(ogs) as client:
        client.send(READY + SHOT_LINE[:20])
        ogs.wait_messages(1)
        client.send(SHOT_LINE[20:])
        assert json.loads(client.line())["type"] == "shot"
    assert ogs.lines == [READY, SHOT_LINE]


@pytest.mark.parametrize("line", [b"garbage\n", b"\xff\n", b"[1]\n", b'{"type":"shot"}\n'])
def test_a_line_that_is_not_a_message_gets_the_error_of_the_real_program(
    ogs: SimOpenGolfSim, line: bytes
) -> None:
    with Client(ogs) as client:
        client.send(line)
        assert client.line() == UNABLE_TO_PARSE
        client.send(SHOT_LINE)  # the connection stays
        assert json.loads(client.line())["type"] == "shot"
    assert ogs.messages[0].raw == line and ogs.messages[0].data is None
    assert len(ogs.shots) == 1


def test_two_lines_in_one_buffer_are_an_error_only_with_the_strict_pacing(
    ogs: SimOpenGolfSim,
) -> None:
    with Client(ogs) as client:
        client.send(READY + SHOT_LINE)
        assert json.loads(client.line())["type"] == "shot"
    with SimOpenGolfSim(strict_pacing=True) as strict:
        with Client(strict) as client:
            client.send(READY + SHOT_LINE)
            assert client.line() == UNABLE_TO_PARSE
            client.send(SHOT_LINE)
            assert json.loads(client.line())["type"] == "shot"
        assert strict.lines == [READY, SHOT_LINE, SHOT_LINE]
        assert len(strict.shots) == 1 and strict.devices == []


def test_a_wait_that_ends_without_the_change_tells_what_arrived(ogs: SimOpenGolfSim) -> None:
    with Client(ogs) as client:
        client.send(READY)
        ogs.wait_device("ready")
        with pytest.raises(AssertionError, match=r"no 1 shot\(s\) in 0.01 s.*device"):
            ogs.wait_shots(1, timeout=0.01)
        with pytest.raises(AssertionError, match="device status 'busy'"):
            ogs.wait_device("busy", timeout=0.01)
        with pytest.raises(AssertionError, match=r"no 2 connection\(s\)"):
            ogs.wait_connections(2, timeout=0.01)


# ---------------------------------------------------------------- the faults, with a raw client


def test_the_answers_for_the_next_shots_come_before_the_normal_answer(ogs: SimOpenGolfSim) -> None:
    ogs.on_shot(refusal(503, "one"), count=2)
    ogs.on_shot(refusal(400, "two", key="Code"), count=1)
    with Client(ogs) as client:
        answers = []
        for _ in range(4):
            client.send(SHOT_LINE)
            answers.append(json.loads(client.line()))
        assert answers[:3] == [
            {"status": 503, "error": "one"},
            {"status": 503, "error": "one"},
            {"Code": 400, "Message": "two"},
        ]
        assert answers[3]["type"] == "shot"
        # An answer for each shot also ends the answers for the next shots.
        ogs.on_shot(refusal(), count=5)
        ogs.on_shot(ECHO)
        client.send(SHOT_LINE)
        assert json.loads(client.line())["type"] == "shot"


def test_a_late_answer_does_not_stop_the_reader_and_keeps_the_order(ogs: SimOpenGolfSim) -> None:
    ogs.on_shot(Answer(b"late\n").after(0.2), count=1)
    with Client(ogs) as client:
        client.send(SHOT_LINE)
        ogs.wait_shots(1)
        client.send(SHOT_LINE)
        first, _ = ogs.wait_shots(2)
        assert client.line() == b"late\n"
        assert time.monotonic() - first.t >= 0.2
        assert json.loads(client.line())["type"] == "shot"


def test_the_connection_closes_after_the_accept_or_after_a_shot(ogs: SimOpenGolfSim) -> None:
    ogs.close_on_accept(count=1)
    with Client(ogs) as client:
        assert client.line() == b""
    ogs.on_shot(ECHO.then_close(), count=1)
    with Client(ogs) as client:
        client.send(SHOT_LINE)
        assert json.loads(client.line())["type"] == "shot"
        assert client.line() == b""
    ogs.close_on_accept()
    for _ in range(2):
        with Client(ogs) as client:
            assert client.line() == b""
    ogs.close_on_accept(0)
    with Client(ogs) as client:
        client.send(SHOT_LINE)
        assert json.loads(client.line())["type"] == "shot"
        ogs.close_connections()
        assert client.line() == b""
    assert ogs.connections == 5


def test_the_server_stops_and_comes_back_on_the_same_port(ogs: SimOpenGolfSim) -> None:
    port = ogs.port
    for _ in range(3):
        with Client(ogs) as client:
            ogs.wait_open(1)
            ogs.stop()
            assert not ogs.listening and ogs.open_connections == 0
            assert client.line() == b""
        ogs.stop()  # no effect
        ogs.start()
        ogs.start()  # no effect
        assert ogs.port == port
    with Client(ogs) as client:
        client.send(SHOT_LINE)
        assert json.loads(client.line())["type"] == "shot"
    assert ogs.connections == 4


def test_a_server_that_does_not_listen_yet_has_its_port() -> None:
    with SimOpenGolfSim(listen=False) as server:
        with pytest.raises(OSError), socket.create_connection(server.address, timeout=0.3):
            pass
        server.start()
        with Client(server) as client:
            client.send(SHOT_LINE)
            assert json.loads(client.line())["type"] == "shot"
        assert server.connections == 1


def test_the_events_go_to_each_open_connection(ogs: SimOpenGolfSim) -> None:
    assert ogs.push_player() == 0
    with Client(ogs) as one, Client(ogs) as two:
        ogs.wait_open(2)
        assert ogs.push_player("Alex") == 2
        assert ogs.push_result(carry=100.0) == 2
        assert ogs.push(b"garbage\n") == 2
        for client in (one, two):
            assert json.loads(client.line()) == {"type": "player", "name": "Alex"}
            result = json.loads(client.line())
            assert result["type"] == "result" and result["data"]["result"]["carry"] == 100.0
            assert client.line() == b"garbage\n"


# ---------------------------------------------------------------- the real output


@pytest.mark.parametrize("persistent", [False, True])
def test_the_real_output_gets_each_answer(ogs: SimOpenGolfSim, persistent: bool) -> None:
    ogs.on_shot(refusal(text="Bad shot"), count=1)
    ogs.on_shot(refusal(499, "Code form", key="Code"), count=1)
    ogs.on_shot(SILENT.then_close(), count=1)
    with Sender(ogs, persistent=persistent, reconnect_s=0.05) as sender:
        assert sender.shot() == SendResult(SendKind.REFUSED, "send failed: Bad shot")
        assert sender.shot() == SendResult(SendKind.REFUSED, "send failed: Code form")
        assert sender.shot().text == "sent (no acknowledgement)"
        assert sender.shot().text == "sent: shot echoed"
        ogs.on_shot(NOT_JSON)
        assert sender.shot().kind is SendKind.FAILED
    assert [m.data for m in ogs.shots] == [SHOT.to_payload()] * 5
    # Per-shot mode: one connection for each shot, and no device message.
    assert [m.connection for m in ogs.shots] == ([1, 1, 1, 2, 2] if persistent else [1, 2, 3, 4, 5])
    assert (ogs.devices == []) is (not persistent)


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("answer", [SILENT, ECHO.after(30.0)])
def test_the_real_output_gets_no_answer_in_time(
    ogs: SimOpenGolfSim, persistent: bool, answer: Answer
) -> None:
    ogs.on_shot(answer)
    with Sender(ogs, persistent=persistent, timeout_s=0.1) as sender:
        assert sender.shot().text == "sent (no acknowledgement)"


def test_the_real_output_connects_again_after_a_stop(ogs: SimOpenGolfSim) -> None:
    with Sender(
        ogs, persistent=True, timeout_s=0.5, reconnect_s=0.05, reconnect_max_s=0.1
    ) as sender:
        sender.output.start()
        ogs.wait_device("ready")
        sender.output.set_device_status("busy")
        ogs.wait_device("busy")
        ogs.stop()
        assert sender.shot().kind is SendKind.NOT_SENT
        ogs.start()
        ogs.wait_connections(2)
        ogs.wait_for(lambda: len(ogs.devices) == 3, "status on the new connection")
        assert ogs.device_statuses() == ["ready", "busy", "busy"]
        assert sender.shot().sent
    ogs.wait_open(0)


def test_the_real_output_gets_the_events(ogs: SimOpenGolfSim) -> None:
    with Sender(ogs, persistent=True) as sender:
        sender.output.start()
        ogs.wait_device("ready")
        ogs.push_player()
        assert sender.got_event.wait(5.0)
        assert sender.events == [{"type": "player", "name": "Jordan"}]
