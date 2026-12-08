"""Reconnect (design 12, issue #32): the link client and a camera service open again at once
on request, not after their reconnect time."""

from __future__ import annotations

import queue
import time
from typing import Any

from conftest import wait_item

from flopshot.cameras.service import CameraEvent, CameraService, ServiceConfig
from flopshot.cameras.test_layer import SyntheticImages, TestCameraLayer
from flopshot.link.client import LinkClient, LinkConnected
from flopshot.link.transport import TcpTransport, TransportError
from flopshot.sim import SimServer


class _Gate(TcpTransport):
    """A TCP transport whose open fails until ``allow`` is set."""

    allow = False

    def open(self) -> None:
        if not self.allow:
            raise TransportError("no port (test)")
        super().open()


def test_link_reconnect_now_opens_the_port_at_once() -> None:
    server = SimServer(port=0, seed=3)
    server.start()
    transport = _Gate("127.0.0.1", server.port)
    client = LinkClient(transport, reconnect_s=30.0)
    client.start()
    try:
        time.sleep(0.3)  # the first open failed: the reader waits 30 s
        assert not client.connected
        transport.allow = True
        t0 = time.monotonic()
        client.reconnect_now()
        wait_item(client.items, lambda it: isinstance(it, LinkConnected), timeout=3.0)
        assert time.monotonic() - t0 < 3.0
        assert client.wait_ready(5.0)
        client.reconnect_now()  # no effect while connected
        time.sleep(0.2)
        assert client.connected
    finally:
        client.stop()
        server.close()


def test_link_stop_ends_the_reconnect_wait() -> None:
    transport = _Gate("127.0.0.1", 9)
    client = LinkClient(transport, reconnect_s=30.0)
    client.start()
    time.sleep(0.2)
    t0 = time.monotonic()
    client.stop()
    assert time.monotonic() - t0 < 3.0


def test_camera_reconnect_now_opens_at_once() -> None:
    layer = TestCameraLayer(SyntheticImages(64, 32))
    layer.fail_opens = 1
    items: queue.Queue[Any] = queue.Queue()
    service = CameraService("a", layer, items.put, ServiceConfig(mode="stream", reconnect_s=30.0))
    service.start()
    try:
        wait_item(items, lambda it: isinstance(it, CameraEvent) and it.kind == "open_failed")
        time.sleep(0.2)
        assert not service.connected
        t0 = time.monotonic()
        service.reconnect_now()
        wait_item(items, lambda it: isinstance(it, CameraEvent) and it.kind == "connected")
        assert time.monotonic() - t0 < 3.0 and service.connected
    finally:
        service.stop()
