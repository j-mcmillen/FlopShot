"""The rule of the text HOST:PORT (issue #361): one function, and each command uses it."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from flopshot import __main__ as app_main
from flopshot.link import check
from flopshot.link.transport import TcpTransport, parse_host_port
from flopshot.runner import cli as runner_cli
from flopshot.runner import livetime

GOOD = [
    ("127.0.0.1:7878", ("127.0.0.1", 7878)),
    ("localhost:1", ("localhost", 1)),
    ("my-pc.local:65535", ("my-pc.local", 65535)),
    ("  127.0.0.1:7878 ", ("127.0.0.1", 7878)),  # white space round the text
    ("127.0.0.1:07878", ("127.0.0.1", 7878)),
    ("[::1]:7878", ("::1", 7878)),  # IPv6: in brackets, as in a URL
    ("[fe80::1%3]:7878", ("fe80::1%3", 7878)),
]
BAD = [
    "",
    " ",
    ":",
    "127.0.0.1",
    "7878",
    ":7878",  # no host
    " :7878",
    "127.0.0.1:",
    "127.0.0.1:x",
    "127.0.0.1:0",
    "127.0.0.1:65536",
    "127.0.0.1:999999999999",
    "127.0.0.1:-1",
    "127.0.0.1:+1",
    "127.0.0.1:1_000",
    "127.0.0.1:78.5",
    "127.0.0.1:\u00b2",  # superscript two: str.isdigit() is true, int() raises
    "127.0.0.1:\u0661",  # a digit that is not ASCII
    "127.0.0.1: 7878",  # white space in the text
    "127.0.0.1 :7878",
    "my pc:7878",
    "::1",  # IPv6 without brackets: the port is not clear
    "::1:7878",
    "[::1]",
    "[::1]7878",
    "[]:7878",
    "[localhost]:7878",
    "[::1:7878",
    "::1]:7878",
    "tcp:127.0.0.1:7878",
    "http://127.0.0.1:7878",
]


@pytest.mark.parametrize(("text", "result"), GOOD)
def test_a_correct_text_gives_the_host_and_the_port(text: str, result: tuple[str, int]) -> None:
    assert parse_host_port(text) == result


@pytest.mark.parametrize("text", BAD)
def test_a_text_that_is_not_correct_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="HOST:PORT"):
        parse_host_port(text)
    with pytest.raises(ValueError, match="HOST:PORT"):
        TcpTransport.from_spec(text)


def test_from_spec_uses_the_rule() -> None:
    link = TcpTransport.from_spec("[::1]:7878")
    assert (link._host, link._port) == ("::1", 7878)


def _livetime(argv: list[str]) -> int:
    livetime.build_parser().parse_args(argv)
    raise AssertionError("the parser accepted the text")


def _link_check(argv: list[str]) -> int:
    code = check.main(argv)  # returns 1 with the text for an argument that is not correct
    assert code == 1
    raise SystemExit(2)


COMMANDS: dict[str, tuple[Callable[[list[str]], int], str]] = {
    "flopshot": (app_main.main, "--tcp"),
    "flopshot-record": (runner_cli.main, "--tcp"),
    "flopshot-link-check": (_link_check, "--tcp"),
    "flopshot-livetime": (_livetime, "--opengolfsim-send"),
}


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize(
    "text",
    [
        "",  # given, but empty: not the same as "not given"
        " ",
        "localhost",
        ":7878",
        "127.0.0.1:0",
        "127.0.0.1:65536",
        "127.0.0.1:\u00b2",
        "::1:7878",
    ],
)
def test_each_command_refuses_the_text_before_it_starts(
    command: str,
    text: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_serial_port(*args: object, **kwargs: object) -> None:
        raise AssertionError("the command went to the serial path")

    monkeypatch.setattr("flopshot.link.transport.SerialTransport", no_serial_port)
    monkeypatch.setattr(check, "SerialTransport", no_serial_port)
    main, option = COMMANDS[command]
    with pytest.raises(SystemExit) as stop:
        main([option, text])
    assert stop.value.code == 2
    with pytest.raises(ValueError) as error:
        parse_host_port(text)
    assert str(error.value) in capsys.readouterr().err  # the error of this option
