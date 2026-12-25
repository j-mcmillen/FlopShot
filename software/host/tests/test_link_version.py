"""The protocol version rule at the connection (issue #429): the client refuses a controller
that is older than the lowest version or later than the latest version that the app knows.
Against the simulated controller. The protocol version 1 is in ``test_link_client.py``."""

from __future__ import annotations

import inspect
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig, make_hello
from helpers import drain, wait_item
from integration_rig import Events

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.config import CoreConfig
from flopshot.core.core import DISCONNECT_TEXT
from flopshot.firmware.update import read_controller
from flopshot.link.client import (
    LinkClient,
    LinkDisconnected,
    LinkReady,
    LinkRefused,
    LinkReleased,
    ProtocolVersionError,
)
from flopshot.link.protocol import KNOWN_PROTOCOLS
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import SimSetup
from flopshot.sim import SimServer
from flopshot.sim.controller import PROTO, PROTOS
from flopshot.ui.firmware_view import controller_now


def _is(kind: type) -> Any:
    return lambda item: isinstance(item, kind)


def test_the_default_upper_limit_is_the_latest_known_version() -> None:
    default = inspect.signature(LinkClient).parameters["max_proto"].default
    assert default == max(KNOWN_PROTOCOLS)


def test_a_later_protocol_is_refused_until_retry(
    sim: SimServer, make_client: Callable[..., LinkClient]
) -> None:
    known = PROTO - 1
    client = make_client(sim, ready=False, max_proto=known, reconnect_s=0.1)
    refused = wait_item(client.items, _is(LinkRefused))
    assert refused.reason == "too_new" and refused.hello.proto == PROTO
    assert f"protocol version {PROTO} " in refused.message
    assert f"this app knows is {known}." in refused.message
    assert "Update the capture app, or load a firmware that this app knows." in refused.message
    lost = wait_item(client.items, _is(LinkDisconnected))
    assert lost.reason == "protocol version refused" and not lost.no_answer
    assert client.refused and not client.wait_ready(0.0)
    with pytest.raises(ProtocolVersionError):
        client.request("get")
    time.sleep(0.6)  # some times reconnect_s: the port stays closed
    assert sim.connections == 1 and not client.connected and not client.transport.is_open
    assert not [i for i in drain(client.items) if isinstance(i, LinkReady)]
    client.retry()
    assert wait_item(client.items, _is(LinkRefused)).reason == "too_new"
    assert sim.connections == 2


def test_a_hello_without_a_version_is_refused_with_a_clear_text(
    sim: SimServer, make_client: Callable[..., LinkClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    send = sim.controller._send_record

    def without_proto(raw: dict[str, Any]) -> None:
        send({k: v for k, v in raw.items() if raw["t"] != "hello" or k != "proto"})

    monkeypatch.setattr(sim.controller, "_send_record", without_proto)
    client = make_client(sim, ready=False)
    refused = wait_item(client.items, _is(LinkRefused))
    assert refused.reason == "too_old" and refused.hello.proto is None
    assert refused.message.startswith("The controller did not tell its protocol version (firmware ")
    assert "needs protocol version 2 or later. Load the firmware again" in refused.message
    assert "None" not in refused.message


def test_the_port_of_a_refused_controller_can_be_released(
    sim: SimServer, make_client: Callable[..., LinkClient]
) -> None:
    """The firmware update needs the port: ``release_port`` also operates after a refusal."""
    client = make_client(sim, ready=False, max_proto=PROTO - 1)
    wait_item(client.items, _is(LinkDisconnected))
    client.release_port()
    wait_item(client.items, _is(LinkReleased))
    client.resume_port()
    client.reconnect_now()
    wait_item(client.items, _is(LinkRefused))


@pytest.mark.parametrize("proto", PROTOS)
def test_each_known_protocol_is_accepted(
    proto: int, make_client: Callable[..., LinkClient]
) -> None:
    server = SimServer(port=0, seed=7, proto=proto)
    server.start()
    try:
        client = make_client(server)
        assert client.hello is not None and client.hello.proto == proto
        assert client.request("get").ok and not client.refused
    finally:
        server.close()


def test_no_upper_limit_accepts_a_later_protocol(
    sim: SimServer, make_client: Callable[..., LinkClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    sim.controller.proto = max(KNOWN_PROTOCOLS) + 1  # only the number in the hello is later
    assert make_client(sim, max_proto=None).hello.proto == max(KNOWN_PROTOCOLS) + 1  # type: ignore[union-attr]
    # The firmware update reads the state of this controller, so that it can replace it.
    info = read_controller("sim", transport_factory=lambda: TcpTransport("127.0.0.1", sim.port))
    assert info.proto == max(KNOWN_PROTOCOLS) + 1 and info.strobe == "disarmed"
    assert info.refusal() is None
    # The default client of the app refuses the same controller.
    client = make_client(sim, ready=False)
    assert wait_item(client.items, _is(LinkRefused)).reason == "too_new"


# --- The core and the windows --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("proto", "reason", "text"),
    [(99, "too_new", "Update the capture app"), (1, "too_old", "Load the firmware again")],
)
def test_the_core_shows_the_reason_and_not_a_new_try(
    tmp_path: Path, proto: int, reason: Any, text: str
) -> None:
    """The status of the refused link keeps the reason: the core does not show the text "The app
    tries to connect again each 2 s", because the client does not try again."""
    rig = Rig(tmp_path)
    message = f"protocol {proto}. {text}."
    now = rig.clock.now_ns()
    rig.core.handle(LinkRefused(now, make_hello(proto=proto), message, reason))
    rig.core.handle(LinkDisconnected(now, "COM5", "protocol version refused"))
    assert rig.messages("error").count(message) == 1
    assert DISCONNECT_TEXT not in rig.messages("warning")
    status = rig.of(out.LinkStatus)[-1]
    assert not status.connected and not status.ready and status.text == message
    assert message in controller_now(True, status).detail
    # The next lost connection is a normal one.
    rig.core.handle(LinkDisconnected(now, "COM5", "cable pulled"))
    assert rig.of(out.LinkStatus)[-1].text == f"{DISCONNECT_TEXT} (cable pulled)"
    assert rig.messages("warning").count(DISCONNECT_TEXT) == 1


def test_the_app_shows_the_refusal_and_connects_after_a_request(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    """The core with its threads, the real link client and the simulated controller. The client
    has the limit of an app that does not know the protocol version of the controller."""
    server, events = sim_setup.server, Events()
    app = CaptureApp(
        SessionParams("version", tmp_path, players=["Jordan"], club="7i", ball="normal"),
        TcpTransport("127.0.0.1", server.port),
        sim_setup.cameras,  # type: ignore[arg-type]
        config=CoreConfig(),
        listeners=[events],
        link_options={"max_proto": PROTO - 1, "reconnect_s": 0.1},
    )
    app.start()
    try:
        text = "Update the capture app"
        events.wait(out.Message, pred=lambda e: e.level == "error" and text in e.text)
        status = events.wait(out.LinkStatus, pred=lambda e: not e.connected and text in e.text)[-1]
        assert text in controller_now(True, status).detail
        time.sleep(0.5)
        assert server.connections == 1 and not events.of(out.LinkStatus, pred=lambda e: e.ready)
        # The user loaded a firmware that the app knows, then "Connect the controller again".
        server.controller.proto = PROTO - 1
        app.command(cmd.Reconnect("controller"))
        events.wait(out.LinkStatus, pred=lambda e: e.ready)
        assert server.connections == 2
    finally:
        app.end()
