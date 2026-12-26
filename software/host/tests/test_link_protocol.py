"""Record parser: the example session lines, hand-made protocol 2 lines, robustness."""

from __future__ import annotations

import json

import numpy as np
import pytest
from helpers import EXAMPLE

from flopshot.link.linklog import read_link_log
from flopshot.link.protocol import (
    KNOWN_PROTOCOLS,
    Ack,
    Cal,
    CalFrame,
    ConsoleText,
    Dump,
    DumpDet,
    DumpEnd,
    DumpRadar,
    Fault,
    Hello,
    ParseError,
    Radar,
    Shot,
    ShotDet,
    ShotEnd,
    State,
    UnknownRecord,
    decode_s24le_b64,
    encode_s24le_b64,
    format_request,
    parse_line,
    parse_request,
)

RECORD = EXAMPLE / "records" / "0001_shot"


def _link_txt_items() -> list:
    lines = (RECORD / "link.txt").read_text(encoding="utf-8").splitlines()
    return [parse_line(line) for line in lines]


def test_example_link_txt_records() -> None:
    items = _link_txt_items()
    shot = items[0]
    assert isinstance(shot, Shot)
    assert shot.id == 1 and shot.trigger == "radar" and shot.trigger_us == 41_203_311
    assert shot.radar_chunks == 16 and shot.det_chunks == 1
    assert shot.camera_trigger_us == [shot.camera_us]
    assert shot.frame_flash_us == [shot.flash_us]
    assert shot.settings is not None and shot.settings["flash_count"] == 3
    assert shot.flags["flashes_in_exposure"] is True
    radar = [it for it in items if isinstance(it, Radar)]
    assert [r.seq for r in radar] == list(range(16))
    assert all(r.id == 1 and r.of == 16 and r.fs == 48_000 for r in radar)
    det = [it for it in items if isinstance(it, ShotDet)]
    assert len(det) == 1 and len(det[0].v) == 30 and det[0].first_us == 41_153_311
    end = items[-1]
    assert isinstance(end, ShotEnd) and end.chunks == 16 and end.det_chunks == 1


def test_example_radar_decodes_to_radar_npy() -> None:
    radar = [it for it in _link_txt_items() if isinstance(it, Radar)]
    data = np.concatenate([r.samples() for r in radar])
    expected = np.load(RECORD / "radar.npy")
    assert data.dtype == np.int32
    np.testing.assert_array_equal(data, expected)


def test_example_link_log_lines() -> None:
    rows = list(read_link_log(EXAMPLE / "link.log"))
    received = [parse_line(r.line) for r in rows if r.direction == "<"]
    sent = [r.line for r in rows if r.direction == ">"]
    assert sent == ["@1 ready 300", "@2 clock"]
    assert parse_request(sent[0]) == (1, "ready 300")
    hello = received[0]
    assert isinstance(hello, Hello)
    assert (hello.fw, hello.proto, hello.ring_s) == ("0.4.0", 2, 16)
    assert hello.boot == 3_660_599_584 and hello.now_us == 11_152_000
    state = received[1]
    assert isinstance(state, State) and state.mode == "normal" and state.seconds == 300
    acks = [it for it in received if isinstance(it, Ack)]
    assert [(a.req, a.cmd, a.ok) for a in acks] == [(1, "ready", True), (2, "clock", True)]
    assert acks[1].now_us == 38_004_011
    assert not any(isinstance(it, ParseError | UnknownRecord | ConsoleText) for it in received)


V2_LINES = {
    "ack_set": '@{"t":"ack","req":17,"cmd":"set","ok":true,"text":"'
    "flash_count          4            (1 to 16) flashes per shot"
    '\\u000aThe value applies from the next shot."}',
    "ack_refused": (
        '@{"t":"ack","req":18,"cmd":"trig","ok":false,"text":"Refused: The sequencer is IDLE."}'
    ),
    "ack_get": (
        '@{"t":"ack","req":3,"cmd":"get","ok":true,"text":"",'
        '"settings":{"flash_count":3,"camera_sync":"strobe"},'
        '"ranges":{"flash_count":[1,16],"camera_sync":["strobe","delay"]}}'
    ),
    "state_idle_fault": (
        '@{"t":"state","state":"idle","reason":"FAULT: The bank voltage is 16.02 V.","fault":true}'
    ),
    "dump": (
        '@{"t":"dump","dump":1,"req":9,"cmd_us":50000000,"from_us":40000000,"to_us":50000000,'
        '"state":"ready","radar":{"fs":48000,"first_us":40000000,"n":480000,"missing":0,'
        '"chunks":1067},"det":{"block_us":5000,"first_us":40000000,"n":2000,"chunks":10},'
        '"mic_us":[41000000],"ignored":[{"us":41000500,"src":"mic"}],"shots":[4],'
        '"settings":{"flash_count":3}}'
    ),
    "dump_radar": (
        '@{"t":"dump_radar","dump":1,"seq":0,"of":1067,"fs":48000,"first_us":40000000,"n":2,'
        '"fmt":"s24le_b64","q":"AQAA//9/","i":"AACAAAAA"}'
    ),
    "dump_det": '@{"t":"dump_det","dump":1,"seq":0,"of":10,"first_us":40000000,"v":[0.98,9999.99]}',
    "dump_end": (
        '@{"t":"dump_end","dump":1,"complete":false,"reason":"A fault stopped the dump.",'
        '"radar_chunks":500,"det_chunks":0,"send_ms":4100}'
    ),
    "fault": '@{"t":"fault","text":"FAULT: test.\\u000aDisconnect the power supply."}',
}


def test_v2_ack_records() -> None:
    a = parse_line(V2_LINES["ack_set"])
    assert isinstance(a, Ack) and (a.req, a.cmd, a.ok, a.text) == (
        17,
        "set",
        True,
        "flash_count          4            (1 to 16) flashes per shot\n"
        "The value applies from the next shot.",
    )
    r = parse_line(V2_LINES["ack_refused"])
    assert isinstance(r, Ack) and r.ok is False and r.text.startswith("Refused")
    g = parse_line(V2_LINES["ack_get"])
    assert isinstance(g, Ack) and g.text == ""
    assert g.settings == {"flash_count": 3, "camera_sync": "strobe"}
    assert g.ranges == {"flash_count": [1, 16], "camera_sync": ["strobe", "delay"]}


def test_v2_state_fault_and_fault_record() -> None:
    s = parse_line(V2_LINES["state_idle_fault"])
    assert isinstance(s, State) and s.state == "idle" and s.fault is True
    f = parse_line(V2_LINES["fault"])
    assert isinstance(f, Fault) and "\n" in f.text


def test_v2_dump_records() -> None:
    d = parse_line(V2_LINES["dump"])
    assert isinstance(d, Dump)
    assert (d.dump, d.req, d.state, d.shots, d.mic_us) == (1, 9, "ready", [4], [41_000_000])
    assert d.radar["chunks"] == 1067 and d.det["n"] == 2000
    assert d.ignored == [{"us": 41_000_500, "src": "mic"}]
    r = parse_line(V2_LINES["dump_radar"])
    assert isinstance(r, DumpRadar) and r.dump == 1
    np.testing.assert_array_equal(r.samples(), [[1, -8_388_608], [8_388_607, 0]])
    det = parse_line(V2_LINES["dump_det"])
    assert isinstance(det, DumpDet) and det.v == [0.98, 9999.99]
    end = parse_line(V2_LINES["dump_end"])
    assert isinstance(end, DumpEnd)
    assert (end.complete, end.radar_chunks, end.det_chunks, end.send_ms) == (False, 500, 0, 4100)


def test_v4_microphone_blank_fields() -> None:
    # Controller link 9: the shot record and the dump record of protocol 4.
    s = parse_line(
        '@{"t":"shot","id":3,"trigger":"radar","mic_us":41209731,"gate":null,'
        '"mic_blank_us":41209011,"mic_blanked":7}'
    )
    assert isinstance(s, Shot) and (s.mic_blank_us, s.mic_blanked) == (41_209_011, 7)
    s = parse_line('@{"t":"shot","id":3,"mic_blank_us":null,"mic_blanked":0}')
    assert isinstance(s, Shot) and (s.mic_blank_us, s.mic_blanked) == (None, 0)
    s = parse_line('@{"t":"shot","id":3,"gate":null}')  # protocol 3: no fields
    assert isinstance(s, Shot) and (s.mic_blank_us, s.mic_blanked) == (None, None)
    d = parse_line('@{"t":"dump","dump":2,"mic_us":[5,9],"mic_blank_us":[3,7]}')
    assert isinstance(d, Dump) and d.mic_us == [5, 9] and d.mic_blank_us == [3, 7]
    d = parse_line(V2_LINES["dump"])
    assert isinstance(d, Dump) and d.mic_blank_us == []
    h = parse_line('@{"t":"hello","fw":"0.6.0","proto":4,"boot":5}')
    assert isinstance(h, Hello) and h.proto == 4 and 4 in KNOWN_PROTOCOLS


def test_v6_calibration_records_are_kept() -> None:
    # Controller link 11.4 (issue #132): typed classes, all the fields stay in raw.
    assert 6 in KNOWN_PROTOCOLS
    lines = (
        '@{"t":"cal","ev":"start","cal":1,"frames":8,"start_us":5,"period_us":255000,'
        '"flash":{"count":8,"width_us":40,"period_us":1500},"used":0,"max":16,"window_s":60}',
        '@{"t":"cal","ev":"end","cal":1,"frames":8,"flashes":64,"complete":true,"reason":null}',
        '@{"t":"calframe","cal":1,"frame":0,"of":8,"camera_us":123456790,"shutter_a":'
        '{"open_us":3},"shutter_b":null,"flash_us":[1,2],"flash_error":null,"flash":'
        '{"count":2},"camera_sync":"strobe","flags":{"flashes_in_exposure":true},'
        '"bank_mv":14480,"bank_t_us":9,"later":1}',
        '@{"t":"calframe","cal":"x"}',
    )
    start, end, frame, bare = (parse_line(line) for line in lines)
    for r, line in zip((start, end, frame, bare), lines, strict=True):
        assert isinstance(r, Cal | CalFrame) and r.raw == json.loads(line[1:])
    assert (start.ev, start.cal, start.frames, start.start_us) == ("start", 1, 8, 5)
    assert (start.period_us, start.used, start.max, start.window_s) == (255_000, 0, 16, 60)
    assert start.flash["count"] == 8 and start.flashes is None and start.complete is None
    assert (end.ev, end.flashes, end.complete, end.reason) == ("end", 64, True, None)
    assert end.start_us is None and end.flash is None
    assert (frame.frame, frame.of, frame.camera_us) == (0, 8, 123456790)
    assert frame.shutter_a == {"open_us": 3} and frame.shutter_b is None
    assert frame.flash_us == [1, 2] and frame.flash_error is None and frame.flash == {"count": 2}
    assert frame.flags == {"flashes_in_exposure": True} and frame.camera_sync == "strobe"
    assert (frame.bank_mv, frame.bank_t_us) == (14480, 9)
    assert bare.cal is None and bare.flash_us == [] and bare.flags == {} and bare.flash is None


def test_unknown_type_and_unknown_fields_are_kept() -> None:
    u = parse_line('@{"t":"future","x":1}')
    assert isinstance(u, UnknownRecord) and u.t == "future" and u.raw == {"t": "future", "x": 1}
    h = parse_line('@{"t":"hello","fw":"0.5.0","proto":3,"boot":5,"new_field":[1,2]}')
    assert isinstance(h, Hello) and h.proto == 3 and h.raw["new_field"] == [1, 2]
    no_t = parse_line('@{"x":1}')
    assert isinstance(no_t, UnknownRecord)


def test_console_text_and_broken_lines() -> None:
    assert parse_line("flopshot> ready 60") == ConsoleText("flopshot> ready 60")
    assert parse_line("") == ConsoleText("")
    cut = parse_line('@{"t":"radar","id":1,"seq":0,"q":"AAAA')
    assert isinstance(cut, ParseError) and "JSON" in cut.error
    assert isinstance(parse_line("@[1,2]"), ParseError)
    assert isinstance(parse_line("@"), ParseError)
    # A wrong type in a field does not stop the parser: the field is None.
    odd = parse_line('@{"t":"shot","id":"one","flash_us":[1,"x",3],"radar":5}')
    assert isinstance(odd, Shot) and odd.id is None and odd.flash_us == [1, 3]
    assert odd.radar == {} and odd.radar_chunks is None
    # An ack without a request number cannot be matched: it stays an unknown record.
    assert isinstance(parse_line('@{"t":"ack","ok":true}'), UnknownRecord)


def test_s24_round_trip_and_errors() -> None:
    values = np.array([0, 1, -1, 8_388_607, -8_388_608, 123_456, -654_321], dtype=np.int32)
    text = encode_s24le_b64(values)
    assert len(text) == 4 * len(values)  # 3 bytes per value: 4 base64 characters
    np.testing.assert_array_equal(decode_s24le_b64(text), values)
    assert decode_s24le_b64("").size == 0
    with pytest.raises(ValueError):
        decode_s24le_b64("AAAAAA==")  # 4 bytes: not a multiple of 3
    with pytest.raises(ValueError):
        decode_s24le_b64("not base64!")
    with pytest.raises(ValueError):
        encode_s24le_b64(np.array([8_388_608]))


def test_radar_samples_check_n() -> None:
    r = parse_line(V2_LINES["dump_radar"].replace('"n":2', '"n":3'))
    assert isinstance(r, DumpRadar)
    with pytest.raises(ValueError):
        r.samples()


def test_format_request() -> None:
    assert format_request(17, "set flash_count 4") == "@17 set flash_count 4"
    assert format_request(999_999, " clock ") == "@999999 clock"
    for bad in (0, 1_000_000):
        with pytest.raises(ValueError):
            format_request(bad, "clock")
    with pytest.raises(ValueError):
        format_request(1, "")
    with pytest.raises(ValueError):
        format_request(1, "info\nready")
    with pytest.raises(ValueError):
        format_request(1, "set x " + "9" * 130)
    assert len(format_request(999_999, "x" * 119)) == 127


def test_parse_request() -> None:
    assert parse_request("@5 dump 10") == (5, "dump 10")
    assert parse_request("@0 clock") is None
    assert parse_request("@1234567 clock") is None
    assert parse_request("@x clock") is None
    assert parse_request("clock") is None
