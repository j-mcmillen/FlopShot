"""The link client gives its port free for the firmware update (``release_port`` and
``resume_port``, capture app design 10.2, issue #195), against the simulated controller."""

from __future__ import annotations

import threading
import time

import pytest
from helpers import drain, wait_item

from flopshot.link.client import (
    LinkClient,
    LinkConnected,
    LinkDisconnected,
    LinkReady,
    LinkReleased,
    NotConnectedNotSent,
)
from flopshot.link.transport import TcpTransport, TransportError
from flopshot.sim import SimServer, controller


class GuardTransport(TcpTransport):
    """A TCP transport that counts its opens and refuses (and records) each open and each
    write while ``forbidden`` is set: the window in which esptool has the port."""

    def __init__(self, port: int) -> None:
        super().__init__("127.0.0.1", port)
        self.forbidden = threading.Event()
        self.opens = 0
        self.violations: list[str] = []

    @property
    def name(self) -> str:
        return "COM_TEST_FW"

    def open(self) -> None:
        if self.forbidden.is_set():
            self.violations.append("open")
            raise TransportError("the test forbids an open now")
        self.opens += 1
        super().open()

    def _write_bytes(self, data: bytes) -> None:
        if self.forbidden.is_set():
            self.violations.append(f"write {data!r}")
            raise TransportError("the test forbids a write now")
        super()._write_bytes(data)


@pytest.fixture
def guarded(sim: SimServer):  # noqa: ANN201
    transport = GuardTransport(sim.port)
    client = LinkClient(transport, reconnect_s=0.05)
    client.start()
    assert client.wait_ready(5.0)
    yield client, transport
    client.stop()


def test_release_closes_the_port_and_reports_it(guarded, sim: SimServer) -> None:  # noqa: ANN001
    client, transport = guarded
    drain(client.items)
    client.release_port()
    assert client.released
    released = wait_item(client.items, lambda i: isinstance(i, LinkReleased), timeout=2.0)
    assert released.port == "COM_TEST_FW"
    assert not transport.is_open and not client.connected
    # The disconnect came before the release report.
    assert not client.wait_ready(0.0)


def test_a_released_client_never_opens_and_never_writes(guarded, sim: SimServer) -> None:  # noqa: ANN001
    client, transport = guarded
    client.release_port()
    wait_item(client.items, lambda i: isinstance(i, LinkReleased), timeout=2.0)
    transport.forbidden.set()
    opens = transport.opens
    # The reconnect requests of the user and many reconnect intervals (0.05 s) pass.
    client.reconnect_now()
    client.retry()
    with pytest.raises(NotConnectedNotSent):
        client.request("stop")
    with pytest.raises(NotConnectedNotSent):
        client.send_console("info")
    time.sleep(0.6)
    assert transport.violations == [] and transport.opens == opens
    assert not [i for i in drain(client.items) if isinstance(i, LinkConnected)]
    transport.forbidden.clear()


def test_resume_opens_the_port_and_does_the_handshake_again(guarded, sim: SimServer) -> None:  # noqa: ANN001
    client, transport = guarded
    client.release_port()
    wait_item(client.items, lambda i: isinstance(i, LinkReleased), timeout=2.0)
    drain(client.items)
    client.resume_port()
    assert not client.released
    wait_item(client.items, lambda i: isinstance(i, LinkConnected), timeout=2.0)
    ready = wait_item(client.items, lambda i: isinstance(i, LinkReady), timeout=5.0)
    assert ready.hello.fw == controller.FW_VERSION
    assert client.request("get").ok


def test_release_while_not_connected_reports_it_once(sim: SimServer) -> None:
    sim.close()  # nobody answers: the client tries to open again and again
    transport = GuardTransport(sim.port)
    client = LinkClient(transport, reconnect_s=0.05)
    client.start()
    try:
        time.sleep(0.2)
        client.release_port()
        wait_item(client.items, lambda i: isinstance(i, LinkReleased), timeout=2.0)
        time.sleep(0.4)
        items = drain(client.items)
        assert not [i for i in items if isinstance(i, LinkReleased | LinkDisconnected)]
    finally:
        client.stop()


def test_a_write_on_its_way_ends_before_release_returns(guarded, sim: SimServer) -> None:  # noqa: ANN001
    """release_port() takes the write lock: after its return no line goes to the port."""
    client, transport = guarded
    order: list[str] = []
    entered, go_on = threading.Event(), threading.Event()
    original = transport.write_line

    def slow_write(line: str) -> None:
        entered.set()
        go_on.wait(2.0)
        original(line)
        order.append("written")

    transport.write_line = slow_write  # type: ignore[method-assign]
    writer = threading.Thread(target=lambda: client.send_console("info"))
    writer.start()
    assert entered.wait(2.0)
    releaser = threading.Thread(target=lambda: (client.release_port(), order.append("released")))
    releaser.start()
    time.sleep(0.1)
    assert order == []  # the release waits for the write on its way
    go_on.set()
    writer.join(2.0)
    releaser.join(2.0)
    assert order == ["written", "released"]
