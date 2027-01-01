"""The persistent OpenGolfSim output gives each event at the time of its arrival, also when the
event comes in the same socket read as another message (issue #601). Only the simulated server of
the tests (``ogs_server.py``) is used."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from typing import Any

import pytest
from ogs_server import Answer, SimOpenGolfSim

import flopshot.output.opengolfsim as ogs
from flopshot.output.opengolfsim import OpenGolfSimOutput, OpenGolfSimShot, SendKind, SendResult

SHOT = OpenGolfSimShot(100.0, 12.0, 1.0, 2500.0)
ECHO_LINE = b'{"type":"shot","shot":{"ballSpeed":100.0}}\n'
WAIT_S = 5.0


def _result(carry: float) -> bytes:
    event = {"type": "result", "data": {"result": {"carry": carry}}}
    return (json.dumps(event) + "\n").encode()


class _Seen:
    """What the output told, in its sequence: ``("shot", kind)``, ``("carry", value)`` and
    ``("status", text)``."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self.items: list[tuple[str, Any]] = []

    def _add(self, name: str, value: Any) -> None:
        with self._changed:
            self.items.append((name, value))
            self._changed.notify_all()

    def event(self, event: dict[str, Any]) -> None:
        self._add("carry", event["data"]["result"]["carry"])

    def shot(self, _token: object, result: SendResult) -> None:
        self._add("shot", result.kind)

    def status(self, text: str) -> None:
        self._add("status", text)

    def of(self, *names: str) -> list[tuple[str, Any]]:
        with self._changed:
            return [item for item in self.items if item[0] in names]

    def wait(self, name: str, count: int) -> None:
        with self._changed:
            ok = self._changed.wait_for(
                lambda: sum(item[0] == name for item in self.items) >= count, WAIT_S
            )
            assert ok, f"{count} x {name} did not come: {self.items}"


@pytest.fixture
def seen() -> _Seen:
    return _Seen()


@pytest.fixture
def server() -> Iterator[SimOpenGolfSim]:
    with SimOpenGolfSim() as srv:
        yield srv


@pytest.fixture
def output(
    server: SimOpenGolfSim, seen: _Seen, monkeypatch: pytest.MonkeyPatch
) -> Iterator[OpenGolfSimOutput]:
    # An idle worker must not wait for a poll: only the data of the server can wake it.
    monkeypatch.setattr(ogs, "IDLE_WAIT_S", 30.0)
    out = OpenGolfSimOutput(
        server.host,
        server.port,
        persistent=True,
        timeout_s=WAIT_S,
        on_status=seen.status,
        on_shot_status=seen.shot,
        on_event=seen.event,
    )
    out.start()
    server.wait_connections(1)
    # The output sends its device status after the connect. The server must have read it before a
    # test closes the connection: a close with data that is not read is a reset, and on Windows a
    # reset can remove the data that the output did not read yet.
    server.wait_device("ready")
    yield out
    out.close(WAIT_S)


SENT = ("shot", SendKind.SENT)
#: The statuses of a start, and of a connection that the server closed.
START = [("status", "not connected"), ("status", "connected")]
LOST = ("status", "disconnected: closed by OpenGolfSim")


def test_a_result_in_the_same_read_as_the_echo(
    server: SimOpenGolfSim, output: OpenGolfSimOutput, seen: _Seen
) -> None:
    server.on_shot(Answer(ECHO_LINE + _result(200.0)))
    output.submit(SHOT)
    seen.wait("carry", 1)
    assert seen.of("shot", "carry") == [SENT, ("carry", 200.0)]


def test_two_results_in_the_same_read_as_the_echo(
    server: SimOpenGolfSim, output: OpenGolfSimOutput, seen: _Seen
) -> None:
    """Also one before the echo: each event comes one time, in the sequence of the server."""
    server.on_shot(Answer(_result(1.0) + ECHO_LINE + _result(2.0) + _result(3.0)))
    output.submit(SHOT)
    seen.wait("carry", 3)
    assert seen.of("shot", "carry") == [("carry", 1.0), SENT, ("carry", 2.0), ("carry", 3.0)]


def test_two_results_in_one_read_without_a_shot(
    server: SimOpenGolfSim, output: OpenGolfSimOutput, seen: _Seen
) -> None:
    server.push(_result(1.0) + _result(2.0))
    seen.wait("carry", 2)
    assert seen.of("carry") == [("carry", 1.0), ("carry", 2.0)]


def test_a_result_that_is_split_over_two_reads(
    server: SimOpenGolfSim, output: OpenGolfSimOutput, seen: _Seen
) -> None:
    """The first part comes with the echo, the other part later."""
    line = _result(200.0)
    server.on_shot(Answer(ECHO_LINE + line[:20]))
    output.submit(SHOT)
    seen.wait("shot", 1)
    assert seen.of("carry") == []
    server.push(line[20:])
    seen.wait("carry", 1)
    assert seen.of("shot", "carry") == [SENT, ("carry", 200.0)]


@pytest.mark.parametrize("end", [b"\n", b""], ids=["line-end", "no-line-end"])
@pytest.mark.parametrize("with_shot", [True, False], ids=["after-echo", "alone"])
def test_a_result_directly_before_a_lost_connection(
    server: SimOpenGolfSim, output: OpenGolfSimOutput, seen: _Seen, with_shot: bool, end: bytes
) -> None:
    line = _result(200.0).rstrip() + end
    if with_shot:
        server.on_shot(Answer(ECHO_LINE + line).then_close())
        output.submit(SHOT)
    else:
        server.push(line)
        server.close_connections()
    seen.wait("carry", 1)
    seen.wait("status", 3)
    told = seen.of("shot", "carry", "status")
    first = [SENT] if with_shot else []
    assert told[: told.index(LOST) + 1] == [*START, *first, ("carry", 200.0), LOST]


def test_a_part_of_a_result_before_a_lost_connection_is_ignored(
    server: SimOpenGolfSim, output: OpenGolfSimOutput, seen: _Seen
) -> None:
    server.on_shot(Answer(ECHO_LINE + _result(200.0)[:20]).then_close())
    output.submit(SHOT)
    seen.wait("status", 3)
    assert seen.of("shot", "carry") == [SENT]
    assert seen.of("status")[:3] == [*START, LOST]
