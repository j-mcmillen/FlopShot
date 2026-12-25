"""Protocol 3 in the link (issues #53 and #54): the new records and fields, the guard of
``ball present`` and the safety paths of the core."""

from __future__ import annotations

import pytest
from conftest import ClientFactory

from flopshot.core.safety import ArmLink, SafeLink, SafetyError, check_command
from flopshot.link.client import (
    GATE_OPEN_ACK_S,
    SLOW_ACK_S,
    TIMEOUT_MARGIN_S,
    CommandRefused,
    ack_timeout,
    needs_arm_key,
)
from flopshot.link.protocol import KNOWN_PROTOCOLS, DumpGated, Shot, State, Watch, parse_line
from flopshot.sim import SimServer


def test_watch_records() -> None:
    start = parse_line(
        '@{"t":"watch","ev":"start","start_us":123456789,"period_us":50000,"flash_div":2,'
        '"width_us":12}'
    )
    assert isinstance(start, Watch)
    assert (start.ev, start.start_us, start.period_us, start.flash_div, start.width_us) == (
        "start",
        123456789,
        50000,
        2,
        12,
    )
    tick = parse_line(
        '@{"t":"watch","ev":"tick","frames":20,"flashes":10,"no_shutter":0,"late":1,"gated":0}'
    )
    assert isinstance(tick, Watch) and tick.frames == 20 and tick.flashes == 10
    assert tick.late == 1
    stop = parse_line(
        '@{"t":"watch","ev":"stop","frames":57,"flashes":29,"no_shutter":0,"gated":1,'
        '"why":"ball present"}'
    )
    assert isinstance(stop, Watch) and stop.why == "ball present" and stop.gated == 1
    bad = parse_line('@{"t":"watch","ev":"start","start_us":"x"}')
    assert isinstance(bad, Watch) and bad.start_us is None


def test_state_gate_fields() -> None:
    s3 = parse_line(
        '@{"t":"state","state":"ready","mode":"normal","seconds":290,"gate":"closed","watch":true}'
    )
    assert isinstance(s3, State) and s3.has_gate and s3.gate == "closed" and s3.watch is True
    none = parse_line(
        '@{"t":"state","state":"ready","mode":"bench","seconds":20,"gate":null,"watch":false}'
    )
    assert isinstance(none, State) and none.has_gate and none.gate is None
    s2 = parse_line('@{"t":"state","state":"ready","mode":"normal","seconds":290}')
    assert isinstance(s2, State) and not s2.has_gate and s2.gate is None and s2.watch is None


def test_shot_gate_and_dump_gated() -> None:
    shot = parse_line('@{"t":"shot","id":4,"gate":"open"}')
    assert isinstance(shot, Shot) and shot.gate == "open"
    shot2 = parse_line('@{"t":"shot","id":4}')
    assert isinstance(shot2, Shot) and shot2.gate is None
    dg = parse_line('@{"t":"dump_gated","gated":[[41000000,"radar"],[41500000,"mic"],[1,2]]}')
    assert isinstance(dg, DumpGated) and dg.gated == [(41000000, "radar"), (41500000, "mic")]
    assert 3 in KNOWN_PROTOCOLS and 2 in KNOWN_PROTOCOLS


@pytest.mark.parametrize(
    ("line", "key"),
    [
        ("ball present", True),
        ("BALL  Present", True),
        ("@3 ball present", True),
        ("ball present now", True),
        ("ball open", True),
        ("ball", False),
        ("ball absent", False),
        ("status", False),
        ("ready 300", True),
        ("calframes 8", True),
    ],
)
def test_needs_arm_key(line: str, key: bool) -> None:
    assert needs_arm_key(line) is key


def test_ack_timeout_of_ball_present() -> None:
    """Controller link 8.6: up to approximately 2.4 s for the records, a refusal after 3 s
    (review finding A2: the app waited 1.4 s)."""
    assert ack_timeout("ball present") == GATE_OPEN_ACK_S + TIMEOUT_MARGIN_S
    assert ack_timeout("ball present") >= 4.0
    assert ack_timeout("ball absent") < SLOW_ACK_S


def test_safe_link_and_arm_link_paths() -> None:
    assert check_command("ball absent") == "ball absent"
    assert check_command("ball") == "ball"
    for bad in ("ball present", "ball Present", "ball present 1", "ball open"):
        with pytest.raises(SafetyError):
            check_command(bad)

    class Rec:
        def __init__(self) -> None:
            self.sent: list[str] = []

        def request(self, command: str, timeout: float | None = None) -> object:
            self.sent.append(command)
            return None

    rec = Rec()
    arm = ArmLink(rec)  # type: ignore[arg-type]
    arm.request("ball present")
    with pytest.raises(SafetyError):
        arm.request("ball absent")
    with pytest.raises(SafetyError):
        arm.request("ball present now")
    with pytest.raises(SafetyError):
        SafeLink(rec).request("ball present")  # type: ignore[arg-type]
    assert rec.sent == ["ball present"]


def test_guard_of_the_client(sim: SimServer, make_client: ClientFactory) -> None:
    client = make_client(sim, arm_guard=True)
    with pytest.raises(CommandRefused):
        client.request("ball present")
    with pytest.raises(CommandRefused):
        client.send_console("ball present")
    with pytest.raises(CommandRefused):
        client.request("ball  PRESENT")
    with pytest.raises(CommandRefused):
        client.request("ball present", arm_key=object())  # not the key of the client
    key = client.arm_key()
    reply = client.request("ball present", arm_key=key)  # IDLE: the firmware refuses it
    assert not reply.ok and reply.text.startswith("Refused: ")
    with pytest.raises(CommandRefused):
        client.request("ball open", arm_key=key)  # the key sends only "ball present"
    assert client.request("ball absent").ok  # anybody may close the gate
    assert client.request("ball").ok
    sent = [ln.split(" ", 1)[1] for ln in sim.controller.lines_received if ln.startswith("@")]
    assert "ball present" in sent


def test_protocol_2_still_accepted(make_client: ClientFactory) -> None:
    server = SimServer(port=0, seed=3, proto=2)
    server.start()
    try:
        client = make_client(server)
        assert client.hello is not None and client.hello.proto == 2
        assert client.hello.fw == "0.4.0-sim"
    finally:
        server.close()
