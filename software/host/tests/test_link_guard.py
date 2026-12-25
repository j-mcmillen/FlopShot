"""The guards of the lines to the controller (issue #340).

Three guards refuse lines that arm the strobe or give a flash: ``check_line`` (link check),
``check_update_line`` (firmware update) and the arm guard of the link client. All three use
``flopshot.link.guard``. No test here opens a port.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from flopshot.firmware.update import UpdateTransport, check_update_line
from flopshot.link.check import SafeTransport, check_line
from flopshot.link.client import CommandRefused, LinkClient, NotConnectedNotSent
from flopshot.link.guard import UnsafeCommand
from flopshot.link.transport import Transport


class Probe(Transport):
    """Keeps the bytes that pass a guard. It has no port."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[bytes] = []

    name = "probe"  # type: ignore[assignment]
    is_open = True  # type: ignore[assignment]

    def open(self) -> None: ...

    def close(self) -> None: ...

    def _read_some(self, timeout: float) -> bytes:
        return b""

    def _write_bytes(self, data: bytes) -> None:
        self.sent.append(data)


def _client() -> LinkClient:
    return LinkClient(Probe(), arm_guard=True)  # not started: a line that passes is "not sent"


def _request(line: str) -> None:
    _client().request(line)


def _console(line: str) -> None:
    _client().send_console(line)


def _write_line(cls: type[SafeTransport]) -> Callable[[str], None]:
    def send(line: str) -> None:
        probe = Probe()
        try:
            cls(probe).write_line(line)
        finally:
            assert probe.sent == []

    return send


def _write_bytes(cls: type[SafeTransport]) -> Callable[[str], None]:
    def send(line: str) -> None:
        probe = Probe()
        try:
            cls(probe)._write_bytes(line.encode("utf-8") + b"\n")
        finally:
            assert probe.sent == []

    return send


LINK_CHECK = {
    "check_line": check_line,
    "SafeTransport.write_line": _write_line(SafeTransport),
    "SafeTransport._write_bytes": _write_bytes(SafeTransport),
}
UPDATE = {
    "check_update_line": check_update_line,
    "UpdateTransport.write_line": _write_line(UpdateTransport),
    "UpdateTransport._write_bytes": _write_bytes(UpdateTransport),
}
CLIENT = {"LinkClient.request": _request, "LinkClient.send_console": _console}
GUARDS = LINK_CHECK | UPDATE | CLIENT
REFUSED = (UnsafeCommand, CommandRefused)

#: Lines whose first word is a safe command. The line reader of the firmware (cmdreq.c,
#: cmdreq_reader_feed) deletes characters (0x08, 0x7F) or forgets the line (0x03): it then sees
#: the text in the second column.
CHANGED_BY_THE_FIRMWARE = [
    ("stop " + 5 * "\x08" + "ready 30", "ready 30"),
    ("stop " + 5 * "\x7f" + "ready 30", "ready 30"),
    ("stop" + 5 * "\x08" + "ready 30", "ready 30"),  # one word for split(): refused before
    ("stop" + 5 * "\x7f" + "ready 30", "ready 30"),
    ("get \x03ready", "ready"),
    ("get " + 4 * "\x7f" + "ready", "ready"),
    ("dump \x03flash", "flash"),
    ("dump " + 5 * "\x7f" + "flash", "flash"),
]


def _line_reader(line: str) -> str:
    """The rules of the firmware line reader for the characters of this test."""
    out = ""
    for c in line:
        if c in "\x08\x7f":
            out = out[:-1]
        elif c == "\x03":
            out = ""
        else:
            out += c
    return out


@pytest.mark.parametrize("guard", GUARDS)
@pytest.mark.parametrize(("line", "seen"), CHANGED_BY_THE_FIRMWARE)
def test_each_guard_refuses_a_line_that_the_firmware_changes(
    guard: str, line: str, seen: str
) -> None:
    assert _line_reader(line) == seen
    for text in (line, "@5 " + line):
        with pytest.raises(REFUSED):
            GUARDS[guard](text)


#: Lines that each guard refused before issue #340 was corrected. A guard never becomes weaker.
REFUSED_BEFORE_BY_ALL = [
    "ready", "ready 30", "@3 ready 30", "@1  ready", "arm", "bench 5", "flash 1", "flashtest",
    "hold", "selftest", "ball present", "@8 ball present", "stop\nready 30", "stop\r\nready",
]  # fmt: skip
REFUSED_BEFORE_BY_TRANSPORTS = [
    "@1", "@", "@x clock", "@0 clock", "@1000000 clock", "@1clock", "@1  clock", "@-1 stop",
    "trig", "set flash_count 4", "disarm", "ball", "INFO", "Stop", "stopp", "help", "@2 @3 stop",
]  # fmt: skip
REFUSED_BEFORE_BY_UPDATE = ["dump", "dump 10", "get", "get flash_count", "stop now", "info info"]
REFUSED_BEFORE_BY_LINK_CHECK = ["status", "shot"]
REFUSED_BEFORE_BY_CLIENT = [
    "READY 30", "Flash 1", "BALL Present", "ball open", "ball present now", '"re"ady 300',
    "re\\ady 300", "re\x1b[Aady 300", "ready\t300", "reéady 300", "@x ready",
]  # fmt: skip

TABLE = [
    *((g, line) for g in GUARDS for line in REFUSED_BEFORE_BY_ALL),
    *((g, line) for g in LINK_CHECK | UPDATE for line in REFUSED_BEFORE_BY_TRANSPORTS),
    *((g, line) for g in UPDATE for line in REFUSED_BEFORE_BY_UPDATE),
    *((g, line) for g in LINK_CHECK for line in REFUSED_BEFORE_BY_LINK_CHECK),
    *((g, line) for g in CLIENT for line in REFUSED_BEFORE_BY_CLIENT),
    ("check_line", ""),
    ("SafeTransport.write_line", ""),
    ("check_update_line", ""),
    ("UpdateTransport.write_line", ""),
]


@pytest.mark.parametrize(("guard", "line"), TABLE)
def test_a_line_that_a_guard_refused_before_is_still_refused(guard: str, line: str) -> None:
    # ValueError: send_console refuses a line end before the guard.
    with pytest.raises((*REFUSED, ValueError)):
        GUARDS[guard](line)


@pytest.mark.parametrize(
    ("check", "lines"),
    [
        (check_line, ["info", "@1 clock", "get", "get flash_count", "@999999 dump 10", "stop"]),
        (check_update_line, ["info", "@1 clock", "status", "@2 shot", "@999999 stop"]),
    ],
)
def test_the_commands_of_each_tool_pass(check: Callable[[str], str], lines: list[str]) -> None:
    for line in lines:
        assert check(line) == line


@pytest.mark.parametrize("line", ["info", "status", "set radar_threshold 7.5", "trig", "ball"])
def test_the_client_guard_lets_other_commands_pass(line: str) -> None:
    for send in CLIENT.values():
        with pytest.raises(NotConnectedNotSent):  # the guard passed; the client has no port
            send(line)


@pytest.mark.parametrize("line", ["calframes 8", "calframes", "@7 calframes 1", "  calframes 8"])
@pytest.mark.parametrize("name", sorted(GUARDS))
def test_each_guard_refuses_the_calibration_frames(name: str, line: str) -> None:
    """Issue #132: ``calframes`` makes the strobe flash. Only the holder of the arm key of the
    link client can send it."""
    with pytest.raises(REFUSED):
        GUARDS[name](line)


def test_only_the_arm_key_permits_the_calibration_frames() -> None:
    client = _client()
    with pytest.raises(CommandRefused):
        client.request("calframes 8", arm_key=object())
    with pytest.raises(NotConnectedNotSent):  # the guard permits it; the port is not open
        client.request("calframes 8", arm_key=client.arm_key())
