"""The health of the controller in the ``hello`` record (issue #429, protocol 7, controller link
section 12): the parser, the link client with the simulated controller, and the names of the
firmware source."""

from __future__ import annotations

import re
from typing import Any

import pytest
from firmware_source import FirmwareSource, read_texts

from flopshot.link.client import LinkClient
from flopshot.link.protocol import (
    CONTROLLER_PARTS,
    KNOWN_PROTOCOLS,
    RESET_REASONS,
    Hello,
    dumps_record,
    parse_line,
)
from flopshot.link.transport import TcpTransport
from flopshot.sim import SimServer, cli

BASE = {"t": "hello", "fw": "0.9.0", "proto": 7, "now_us": 123, "boot": 456, "ring_s": 16}


def _hello(**fields: Any) -> Hello:
    item = parse_line(dumps_record(BASE | fields))
    assert isinstance(item, Hello)
    return item


def test_the_parser_gives_the_reset_and_the_failed_parts() -> None:
    assert 7 in KNOWN_PROTOCOLS
    h = _hello(reset="brownout", failed=["mic", "radar"])
    assert (h.reset, h.failed) == ("brownout", ("mic", "radar"))
    assert _hello(reset="power_on", failed=[]).failed == ()
    # A later firmware can have more names: the parser keeps them.
    assert _hello(reset="new_word", failed=["new_part"]).failed == ("new_part",)


def test_absent_fields_are_none_and_not_an_empty_list() -> None:
    h = _hello()
    assert h.reset is None and h.failed is None


@pytest.mark.parametrize("failed", ["radar", 1, None, {"radar": 1}, [1], [["radar"]]])
def test_a_wrong_type_is_not_known(failed: Any) -> None:
    """As the other fields: no exception and no parse error, the value is None. It is never
    the empty list, which tells that all parts started."""
    h = _hello(reset=5, failed=failed)
    assert h.reset is None and h.failed is None and h.boot == 456


def test_a_text_next_to_a_wrong_item_stays() -> None:
    assert _hello(failed=[1, "radar"]).failed == ("radar",)


def _client_hello(**sim_args: Any) -> Hello:
    server = SimServer(port=0, seed=5, **sim_args)
    server.start()
    client = LinkClient(TcpTransport("127.0.0.1", server.port))
    client.start()
    try:
        assert client.wait_ready(10) and client.hello is not None
        return client.hello
    finally:
        client.stop()
        server.close()


def test_the_client_gets_the_health_from_the_simulated_controller() -> None:
    h = _client_hello(reset_reason="brownout", health_failed=("mic", "radar"))
    assert (h.fw, h.proto, h.reset, h.failed) == ("0.9.0-sim", 7, "brownout", ("mic", "radar"))
    assert list(h.raw)[-3:] == ["reset", "failed", "sim"]
    h = _client_hello()
    assert (h.reset, h.failed) == ("power_on", ())


def test_protocol_6_has_no_health() -> None:
    h = _client_hello(proto=6, reset_reason="brownout", health_failed=("radar",))
    assert (h.fw, h.proto, h.reset, h.failed) == ("0.8.0-sim", 6, None, None)
    assert "reset" not in h.raw and "failed" not in h.raw


def test_the_names_are_the_names_of_the_firmware() -> None:
    fw = FirmwareSource(read_texts())
    parts = fw.names_of_switch("link_fmt.c", "const char *link_part_name")
    assert tuple(parts.values()) == CONTROLLER_PARTS
    enum = fw.texts["link_fmt.h"].split("LINK_PART_ADC = 0")[1].split("LINK_PART_COUNT")[0]
    assert ["LINK_PART_ADC", *re.findall(r"LINK_PART_\w+", enum)] == list(parts)
    words = fw.names_of_switch("main.c", "const char *reset_reason_word")
    assert tuple(words.values()) == RESET_REASONS
    # app_main() puts each part in the set, each with its own error value.
    bits = re.findall(r"link_part_bit\((LINK_PART_\w+), (\w+) != ESP_OK\)", fw.texts["main.c"])
    assert [part for part, _ in bits] == list(parts)
    calls = {"ADC": "board_adc", "STROBE": "strobe", "LINK": "link", "CAMERA": "camera",
             "MIC": "mic", "RADAR": "radar", "SEQUENCER": "shot", "DUMP": "dump"}  # fmt: skip
    for part, error in bits:
        call = calls[part.removeprefix("LINK_PART_")]
        assert f"esp_err_t {error} = {call}_init();" in fw.texts["main.c"], part


def test_the_options_of_the_simulator(capsys: pytest.CaptureFixture[str]) -> None:
    parser = cli.build_parser()
    args = parser.parse_args(["--health-fail", "radar,mic", "--reset-reason", "brownout"])
    assert args.health_fail == ("mic", "radar") and args.reset_reason == "brownout"
    args = parser.parse_args([])
    assert args.health_fail == () and args.reset_reason == "power_on" and args.proto == 7
    wrong = (
        ["--health-fail", "radio"],
        ["--reset-reason", "heat"],
        ["--proto", "6", "--health-fail", "radar"],
        ["--proto", "6", "--reset-reason", "panic"],
    )
    for argv in wrong:
        with pytest.raises(SystemExit):
            cli.main(argv)
    assert "need --proto 7" in capsys.readouterr().err
