"""The firmware, the simulated controller and the parser of the app agree (issue #429).

Two sources give the side of the firmware:

- **The record lines that the C code makes.** The fixture ``lines`` compiles the host test of the
  firmware (``software/firmware/test/test_host.c``, with the sources that ``run_host_tests.sh``
  names) and runs only its tests that write record lines (the argument ``lines``). With no C
  compiler these tests are skipped.
- **The console texts of the firmware source** (``firmware_source.py``). No host test compiles
  ``cmdline.c``, ``main.c``, ``settings.c``, ``shot.c`` and ``dump.c`` (they need ESP-IDF), so the
  texts of the acks come from the source as text. These tests need no compiler.

**The limit of the tests of the acks.** They compare the texts of the simulated controller with the
texts of the firmware source. No test runs the C code of a command. The table ``CASES`` was made by
hand from the source: it tells which text belongs to a command in a state, and the value of ``ok``.
Thus a changed text of the firmware is found, but these changes of the firmware are not found: a
different ``ok`` (the return value of a command), a different condition for a text, and one more
line in an answer. After such a change, change ``CASES`` by hand.

The firmware is the truth. If a test here fails after a change of the firmware, change the parser
or the simulator (and controller-link.md), not the test. The versions and the fields of the
``hello`` record are not in this file: they come from the two sides.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

import pytest
from firmware_source import FirmwareSource, read_texts
from test_sim_calframes import Rig
from test_sim_stop import Lines

from flopshot.core import arm
from flopshot.link import protocol
from flopshot.link.protocol import dumps_record, parse_line
from flopshot.radarbench.replay import NoCompilerError, find_compiler
from flopshot.sim import console, controller
from flopshot.sim import settings as cfg

FIRMWARE = Path(__file__).resolve().parents[2] / "firmware"
RUN_SCRIPT = FIRMWARE / "test" / "run_host_tests.sh"
TEST_HOST = FIRMWARE / "test" / "test_host.c"
STUBS = FIRMWARE / "test" / "stubs"
TEXTS = read_texts()

Json = dict[str, Any]


# --- The lines of the firmware ----------------------------------------------------------------


#: The time limits (s) of the C compiler and of the C test. The two need some seconds.
COMPILE_S, RUN_S = 300.0, 120.0


def _run(command: list[str], what: str, limit_s: float) -> subprocess.CompletedProcess[str]:
    """Run a program with a time limit. A program that does not end in time fails the test."""
    try:
        return subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=limit_s
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"{what} did not end in {limit_s:g} s, so the test stopped it")


def test_a_program_that_does_not_end_fails_the_test() -> None:
    with pytest.raises(pytest.fail.Exception, match=r"the C test did not end in 0\.5 s"):
        _run([sys.executable, "-c", "import time; time.sleep(60)"], "the C test", 0.5)


@pytest.fixture(scope="module")
def lines(tmp_path_factory: pytest.TempPathFactory) -> list[str]:
    """The record lines that the C code of the firmware makes."""
    try:
        compiler = find_compiler()
    except NoCompilerError as exc:
        pytest.skip(f"the host test of the firmware needs a C compiler: {exc}")
    folder = tmp_path_factory.mktemp("firmware-lines")
    program, output = folder / "test_host.exe", folder / "lines.txt"
    names = re.findall(r'"\$MAIN/(\w+\.c)"', RUN_SCRIPT.read_text(encoding="utf-8"))
    assert "link_fmt.c" in names
    command = [*compiler, "-std=gnu17", "-O1", f"-I{STUBS}", f"-I{FIRMWARE / 'main'}"]
    command += [str(TEST_HOST), *(str(FIRMWARE / "main" / name) for name in names)]
    done = _run([*command, "-lm", "-o", str(program)], "the C compiler", COMPILE_S)
    assert done.returncode == 0, f"the C compiler gave an error:\n{done.stderr}"
    done = _run([str(program), str(output), "lines"], "the C test", RUN_S)
    assert done.returncode == 0, f"a check of the C test failed:\n{done.stdout}"
    return output.read_text(encoding="ascii").splitlines()


@pytest.fixture(scope="module")
def firmware(lines: list[str]) -> list[Json]:
    return [json.loads(line[1:]) for line in lines]


#: Fields of the ``shot`` record without a field in ``protocol.Shot``: the app reads them from
#: ``raw``. Each other field of each record has a field in its class.
ONLY_RAW = {
    "shot": {
        "shutter_a", "shutter_b", "flash", "camera_sync", "camera_delay_us", "trigger_high_us",
        "shutter_open_level", "bank_mv", "bank_t_us", "ignored_triggers",
    }
}  # fmt: skip


def test_each_line_parses_as_its_record_and_keeps_its_values(lines: list[str]) -> None:
    for line in lines:
        record, raw = parse_line(line), json.loads(line[1:])
        name = "".join(word.capitalize() for word in raw["t"].split("_"))
        name = {"Calframe": "CalFrame"}.get(name, name)
        assert type(record).__name__ == name, line[:200]
        assert isinstance(record, protocol.Record) and record.raw == raw
        typed = {f.name for f in fields(record)} - {"raw", "has_gate"}
        assert raw.keys() - typed - {"t"} == ONLY_RAW.get(raw["t"], set()), raw["t"]
        for key in typed & raw.keys():
            value = getattr(record, key)
            if key == "gated" and raw["t"] == "dump_gated":
                value = [list(pair) for pair in value]
            if key == "failed" and raw["t"] == "hello":  # the parser gives a tuple of the names
                assert isinstance(value, tuple)
                value = list(value)
            assert (type(value), value) == (type(raw[key]), raw[key]), (raw["t"], key)


def test_the_lines_have_each_record_type_of_the_firmware_and_of_the_parser(
    firmware: list[Json],
) -> None:
    fw = FirmwareSource(TEXTS)
    source = fw.texts["link_fmt.c"] + fw.texts["link.c"] + fw.texts["dump.c"]
    made = set(re.findall(r'jsonw_key\(w, "t"\);\s*jsonw_str\(w, "(\w+)"\)', source))
    made |= set(re.findall(r'linkf_(?:radar|det)\(&w, "(\w+)"', source))
    assert {raw["t"] for raw in firmware} == made == set(protocol._MAKERS)


def _one(lines: list[str], start: Json) -> Any:
    """The one record whose first fields are ``start``."""
    text = dumps_record(start)[:-1] + ","
    found = [line for line in lines if line.startswith(text)]
    assert len(found) == 1, (text, len(found))
    return parse_line(found[0])


#: Values of ``test_contract_lines`` of test_host.c: the first fields of a line, then the others.
VALUES: list[tuple[Json, Json]] = [
    ({"t": "shot_end", "id": 7}, {"chunks": 16, "det_chunks": 1}),
    ({"t": "shot_det", "id": 7}, {"seq": 0, "of": 1, "first_us": 41153000,
                                  "v": [0.0, 0.5, 1234.56]}),
    ({"t": "dump_det", "dump": 2}, {"seq": 9, "of": 11, "first_us": 31005000,
                                    "v": [0.0, 0.5, 1234.56]}),
    ({"t": "state", "state": "ready", "mode": "normal", "seconds": 300},
     {"gate": "closed", "watch": True, "has_gate": True}),
    ({"t": "state", "state": "ready", "mode": "normal", "seconds": 120},
     {"gate": "open", "watch": False, "has_gate": True}),
    ({"t": "state", "state": "ready", "mode": "bench"},
     {"seconds": 60, "gate": None, "watch": False, "has_gate": True}),
    ({"t": "state", "state": "idle", "reason": "The command 'stop' was given."}, {"fault": False}),
    ({"t": "watch", "ev": "start", "start_us": 123456789},
     {"period_us": 52631, "flash_div": 2, "width_us": 12}),
    ({"t": "watch", "ev": "tick", "frames": 57},
     {"flashes": 29, "no_shutter": 3, "late": 2, "gated": 1}),
    ({"t": "watch", "ev": "stop", "frames": 57}, {"gated": 1, "why": "ball present"}),
    ({"t": "cal", "ev": "start", "cal": 1},
     {"frames": 8, "start_us": 123456789, "period_us": 255000, "used": 4, "max": 16,
      "window_s": 60, "flash": {"count": 8, "width_us": 40, "period_us": 1500}}),
    ({"t": "cal", "ev": "end", "cal": 1},
     {"frames": 8, "flashes": 64, "complete": True, "reason": None}),
    ({"t": "cal", "ev": "end", "cal": 2},
     {"flashes": 0, "complete": False,
      "reason": "The sequencer was not in READY with the closed ball gate."}),
    ({"t": "calframe", "cal": 1, "frame": 7},
     {"of": 8, "camera_us": 123456790, "flash_us": [], "flash_error": "The strobe is not armed.",
      "bank_mv": None, "bank_t_us": None}),
    ({"t": "shot", "id": 8},
     {"trigger": "manual", "trigger_us": 123456700, "radar_us": None, "mic_us": None,
      "camera_us": 123456790, "flash_us": [], "frame_flash_us": [[]], "gate": None,
      "camera_trigger_us": [123456790], "mic_blank_us": None, "mic_blanked": 0,
      "radar": {"fs": 48000, "first_us": None, "n": 0, "missing": 0, "chunks": 0,
                "det_chunks": 0}}),
    ({"t": "dump", "dump": 2, "req": 41},
     {"cmd_us": 41000000, "from_us": 31000000, "to_us": 41000000, "state": "ready",
      "radar": {"fs": 48000, "first_us": 31000000, "n": 480000, "missing": 480, "chunks": 1067},
      "det": {"block_us": 5000, "first_us": 31005000, "n": 1999, "chunks": 10},
      "mic_us": [32000000, 33000000], "mic_blank_us": [32500000],
      "ignored": [{"us": 34000000, "src": "radar"}, {"us": 35000000, "src": "mic"}],
      "shots": [6, 7]}),
    ({"t": "dump", "dump": 2, "req": None}, {"req": None}),
    ({"t": "dump_end", "dump": 2},
     {"complete": True, "reason": None, "radar_chunks": 1067, "det_chunks": 10,
      "send_ms": 12034}),
    ({"t": "dump_end", "dump": 3},
     {"complete": False, "reason": "The strobe monitor found a fault.", "radar_chunks": 12}),
    ({"t": "ack", "req": 17}, {"cmd": "clock", "ok": True, "text": "", "now_us": 41203311}),
    ({"t": "ack", "req": 18}, {"cmd": "get", "ok": True, "text": ""}),
    ({"t": "ack", "req": 19}, {"cmd": "nonsense", "ok": False,
                               "text": 'Refused: "a\\b" c\nThe second line.'}),
]  # fmt: skip


@pytest.mark.parametrize(("start", "expected"), VALUES, ids=lambda x: "-".join(map(str, x)))
def test_the_values_that_the_c_code_got_arrive_in_the_app(
    lines: list[str], start: Json, expected: Json
) -> None:
    record = _one(lines, start)
    assert {name: getattr(record, name) for name in expected} == expected


def _shutter(
    open_us: int | None, close_us: int | None, edges: int, us: list[int], level: list[int]
) -> Json:
    keys = ("open_us", "close_us", "edges", "edge_us", "edge_level")
    return dict(zip(keys, (open_us, close_us, edges, us, level), strict=True))


#: The complete ``shot`` records of ``test_contract_lines``. Shot 8 has almost no values. Shot 9
#: has a different value in each field, so that a field with the value of another field is found
#: (the flags have two values only).
SHOTS: dict[int, Json] = {
    8: {
        "t": "shot", "id": 8, "trigger": "manual", "trigger_us": 123456700, "radar_us": None,
        "mic_us": None, "camera_us": 123456790, "shutter_a": _shutter(None, None, 0, [], []),
        "shutter_b": _shutter(None, None, 0, [], []), "flash_us": [],
        "flash_error": "The strobe is not armed.",
        "flash": {"count": 8, "width_us": 12, "period_us": 1750, "delay_us": 200},
        "camera_sync": "strobe", "camera_delay_us": 2000, "trigger_high_us": 1000,
        "shutter_open_level": 0, "bank_mv": None, "bank_t_us": None,
        "flags": {"flashes_in_exposure": False, "shutter_timeout": False, "shutter_a_seen": False,
                  "shutter_b_seen": False, "mic_seen": False, "aborted": False, "radar_ok": False},
        "ignored_triggers": 0,
        "radar": {"fs": 48000, "first_us": None, "n": 0, "missing": 0, "chunks": 0,
                  "det_chunks": 0},
        "settings": cfg.default_settings(),
        "camera_trigger_us": [123456790], "frame_flash_us": [[]], "gate": None,
        "mic_blank_us": None, "mic_blanked": 0, "club_flash_us": [], "club_flash_error": None,
        "ball_start": None, "club_speed_mps": None, "impact_pred_us": None,
    },
    9: {
        "t": "shot", "id": 9, "trigger": "mic", "trigger_us": 50000100, "radar_us": 50000200,
        "mic_us": 50000300, "camera_us": 50000400,
        "shutter_a": _shutter(50002001, 50009001, 5, [50002001, 50009001], [0, 1]),
        "shutter_b": _shutter(50002002, 50009002, 7, [50002002], [1]),
        "flash_us": [50003000, 50004234], "flash_error": "The strobe monitor found a fault.",
        "flash": {"count": 3, "width_us": 11, "period_us": 1234, "delay_us": 210},
        "camera_sync": "delay", "camera_delay_us": 345, "trigger_high_us": 678,
        "shutter_open_level": 1, "bank_mv": 14480, "bank_t_us": 49999000,
        "flags": {"flashes_in_exposure": None, "shutter_timeout": False, "shutter_a_seen": True,
                  "shutter_b_seen": True, "mic_seen": True, "aborted": False, "radar_ok": True},
        "ignored_triggers": 12,
        "radar": {"fs": 48000, "first_us": 49950000, "n": 7200, "missing": 48, "chunks": 16,
                  "det_chunks": 1},
        "settings": cfg.default_settings() | {
            "flash_count": 3, "flash_width_us": 11, "flash_period_us": 1234,
            "flash_delay_us": 210, "camera_sync": "delay", "camera_delay_us": 345,
            "trigger_high_us": 678, "shutter_open_level": 1,
        },
        "camera_trigger_us": [50000400], "frame_flash_us": [[50003000, 50004234]],
        "gate": "open", "mic_blank_us": 50000250, "mic_blanked": 13,
        "club_flash_us": [49990000, 49995000], "club_flash_error": "The strobe is disarmed.",
        "ball_start": "mic", "club_speed_mps": 12.5, "impact_pred_us": 50000350,
        "club_pass_us": 49996000, "mic_early_ignored": 2,
    },
}  # fmt: skip


@pytest.mark.parametrize("number", SHOTS)
def test_each_field_of_a_shot_has_its_own_value(lines: list[str], number: int) -> None:
    raw = _one(lines, {"t": "shot", "id": number}).raw
    # The text of the JSON object: also the sequence and the types.
    assert json.dumps(raw, indent=1) == json.dumps(SHOTS[number], indent=1)


@pytest.mark.parametrize(
    ("req", "file", "function", "calls"),
    [
        (17, "main.c", "static void clock_fields(", {"now_us": "jsonw_i64"}),
        (18, "settings.c", "static void get_ack_fields(",
         {"settings": "settings_json", "ranges": "settings_ranges_json"}),
    ],
    ids=["clock", "get"],
)  # fmt: skip
def test_the_extra_fields_of_an_ack_are_those_of_the_firmware_source(
    lines: list[str], req: int, file: str, function: str, calls: dict[str, str]
) -> None:
    """test_host.c cannot call these two functions (their files need ESP-IDF), so it writes the
    fields again. Here the lines and the source must have the same names and the same calls."""
    body = FirmwareSource(TEXTS).body(file, function)
    found = re.findall(r'jsonw_key\(w, "(\w+)"\);\s*(\w+)\(w\b', body)
    assert found == list(calls.items()) and body.count("jsonw_key(") == len(found)
    raw = _one(lines, {"t": "ack", "req": req}).raw
    assert list(raw) == ["t", "req", "cmd", "ok", "text", *calls]


def test_the_radar_samples_and_the_texts_with_special_characters_arrive(lines: list[str]) -> None:
    for start in ({"t": "radar", "id": 7}, {"t": "dump_radar", "dump": 2}):
        chunk = _one(lines, start)
        assert chunk.samples().T.tolist() == [
            [0, 1, -1, 8388607, -8388608, 123456], [-123456, 5, 4, 3, 2, 1],
        ]  # fmt: skip
    faults = [r.text for r in map(parse_line, lines) if isinstance(r, protocol.Fault)]
    assert 'FAULT: "a\\b"\nThe second line.' in faults


def test_the_settings_of_the_get_ack_and_the_lines_of_set_are_those_of_the_simulator(
    lines: list[str],
) -> None:
    ack = _one(lines, {"t": "ack", "req": 18})
    settings, ranges = cfg.default_settings(), cfg.ranges()
    # The text of the JSON object: also the sequence and the types.
    assert json.dumps(ack.settings) == json.dumps(settings)
    assert json.dumps(ack.ranges) == json.dumps(ranges)
    answers = [r for r in map(parse_line, lines) if isinstance(r, protocol.Ack) and r.cmd == "set"]
    assert [r.text for r in answers] == [
        cfg.SPEC_BY_NAME[name].table_line(value) for name, value in settings.items()
    ]


def test_the_simulator_cuts_a_long_answer_as_the_firmware(lines: list[str]) -> None:
    # test_lines() of test_host.c: 5999 characters, two quotes and a line feed again and again.
    quotes = ('""\n' * 2000)[:5999]
    worst = [r for r in map(parse_line, lines) if isinstance(r, protocol.Ack) and r.text]
    cut = [r.text for r in worst if r.text.endswith("...")]
    assert cut == [console.ack_text(quotes)]
    assert console.ack_text('Refused: "a\\b"\tc\r\nThe second line. \n\n') in {
        r.text for r in worst
    }
    assert console.ack_text("a" * 1000 + " \n") == "a" * 1000  # controller-link.md 7.1
    assert console.ack_text("a" * 1001) == "a" * 997 + "..."


# --- The records of the simulator -------------------------------------------------------------


def _simulated(cameras: bool) -> list[Json]:
    """Lines of each record type, from the simulated controller with its newest protocol."""
    rig = Rig("watch_flash_div 2", "watch_hz 19", arm=None, cameras=cameras)
    out: list[Json] = []

    def ask(command: str) -> None:
        rig.ask(command)
        out.extend(rig.out.take())

    def run(us: int) -> None:
        rig.run(us)
        out.extend(rig.out.take())

    def dump(line: str) -> None:
        rig.ctl.handle_line(line)
        end = time.monotonic() + 30
        while rig.ctl.dump_active:
            assert time.monotonic() < end, "the dump did not end"
            time.sleep(0.005)
        out.extend(rig.out.take())

    for command in ("info", "clock", "get", "nonsense", "set radar_threshold 7"):
        ask(command)
    rig.ctl.inject_shot("mic")  # IDLE: a microphone event only
    ask("ready 60")
    run(1_200_000)
    rig.ctl.inject_shot("radar")  # the gate is closed: gated
    ask("calframes 2")
    run(1_500_000)
    for trigger in ("trig", "radar", "mic"):
        ask("ball present")
        if trigger == "trig":
            ask("trig")
        else:
            rig.ctl.inject_shot(trigger)
        rig.ctl.inject_shot("radar")  # a shot runs: ignored
        run(1_500_000)
    dump("@90 dump 10")
    ask("stop")
    run(10_000)
    # A shot with the radar curve (protocol 10): the two optional fields of the record.
    ask("set club_auto 2")
    ask("ready 60")
    ask("ball present")
    rig.ctl.inject_shot("radar")
    run(1_500_000)
    # Firmware 0.16.0: also the mark of an estimate at the end of the table.
    rig.ctl.club_speed_mps = 31.28
    ask("ball present")
    rig.ctl.inject_shot("radar")
    run(1_500_000)
    ask("stop")
    run(10_000)
    ask("set club_auto 0")
    ask("ready bench 60")
    rig.ctl.inject_fault()
    run(10_000)
    dump("dump 1")  # no request number
    return out


@pytest.fixture(scope="module")
def simulated() -> list[Json]:
    return _simulated(True) + _simulated(False)


def kind(raw: Json) -> str:
    """The kind of a line: lines of one kind have the same fields."""
    name = str(raw["t"])
    if name == "ack":
        extra = [key for key in ("now_us", "settings") if key in raw]
        return " ".join([name, *extra])
    return (
        f"{name} {raw.get('ev') or raw.get('state')}" if name in ("cal", "watch", "state") else name
    )


def shape(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """The keys in their sequence and the JSON types of a value: pairs (path, type)."""
    if isinstance(value, dict):
        yield path, "object"
        for key, item in value.items():
            yield from shape(item, f"{path}.{key}")
    elif isinstance(value, list):
        yield path, "list"
        for item in value:
            yield from shape(item, f"{path}[]")
    else:
        yield path, "null" if value is None else type(value).__name__


def keys(raw: Json) -> str:
    """The keys of a line in their sequence, also of the objects in it (not in a list)."""
    return ",".join(
        f"{key}{{{keys(value)}}}" if isinstance(value, dict) else key for key, value in raw.items()
    )


def shapes(records: list[Json]) -> tuple[dict[str, set[str]], dict[tuple[str, str], set[str]]]:
    """For each kind the sequences of keys, and for each path of a kind the JSON types."""
    sequences: dict[str, set[str]] = {}
    types: dict[tuple[str, str], set[str]] = {}
    for raw in records:
        name = kind(raw)
        sequences.setdefault(name, set()).add(keys(raw))
        for path, word in shape(raw):
            types.setdefault((name, path), set()).add(word)
    return sequences, types


def record_differences(firmware: list[Json], simulated: list[Json]) -> list[str]:
    """Each difference of the fields, their sequence and their types, in words."""
    # The one field that only the simulator has: it tells that it is not the firmware.
    simulated = [{k: v for k, v in raw.items() if k != "sim"} for raw in simulated]
    (a, a_types), (b, b_types) = shapes(firmware), shapes(simulated)
    out = [f"{name}: only one side has it" for name in sorted(a.keys() ^ b.keys())]
    for name in a.keys() & b.keys():
        if a[name] != b[name]:
            out.append(f"{name}: firmware {sorted(a[name])}, simulator {sorted(b[name])}")
    for place, words in b_types.items():
        if place[0] in a and not words <= a_types.get(place, set()):
            out.append(f"{place}: firmware {a_types.get(place)}, simulator {words}")
    return out


def test_the_records_of_the_simulator_have_the_fields_and_types_of_the_firmware(
    firmware: list[Json], simulated: list[Json]
) -> None:
    assert FirmwareSource(TEXTS).define("LINK_PROTO") == controller.PROTO
    assert record_differences(firmware, simulated) == []
    # The comparison sees the content of the lists, not only empty lists.
    seen = shapes(simulated)[1].keys()
    for place in (
        ("dump", ".ignored[].us"), ("dump", ".shots[]"), ("dump", ".mic_us[]"),
        ("dump_gated", ".gated[][]"), ("shot", ".frame_flash_us[][]"), ("shot_det", ".v[]"),
        ("calframe", ".flash_us[]"),
    ):  # fmt: skip
        assert place in seen


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r | {"new": 1},
        lambda r: {k: v for k, v in r.items() if k != "send_ms"},
        lambda r: dict(reversed(r.items())),
        lambda r: r | {"send_ms": "12"},
        lambda r: r | {"complete": 1},
        lambda r: r | {"radar_chunks": 1.5},
    ],
    ids=["new", "gone", "sequence", "text", "bool", "float"],
)
def test_a_change_of_a_record_is_found(
    firmware: list[Json], simulated: list[Json], change: Callable[[Json], Json]
) -> None:
    changed = [change(r) if r["t"] == "dump_end" else r for r in simulated]
    assert record_differences(firmware, changed)


# --- The acks ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class T:
    """A text of the firmware source: the literal of a function that starts with ``start``, with
    its values. ``refused``: the function ``refused`` of the firmware writes "Refused: " before
    it."""

    file: str
    function: str
    start: str
    values: tuple[Any, ...] = ()
    refused: bool = False

    def text(self, fw: FirmwareSource) -> str:
        text = fw.literal(self.file, self.function, self.start)
        text = text % self.values if self.values else text
        return f"Refused: {text}" if self.refused else text


def R(file: str, function: str, start: str) -> T:  # noqa: N802
    return T(file, function, start, refused=True)


@dataclass(frozen=True)
class L:
    """The line of a whole-number setting in the answer to ``set``."""

    name: str
    value: int

    def text(self, fw: FirmwareSource) -> str:
        s = next(s for s in fw.settings() if s.name == self.name)
        return f"{s.name:<20} {self.value:<8} {s.unit:<3} ({s.low} to {s.high}) {s.help}"


@dataclass(frozen=True)
class D:
    """A text that is a ``#define`` of the firmware: a refusal, or with ``refused`` False a line
    of an answer."""

    name: str
    refused: bool = True

    def text(self, fw: FirmwareSource) -> str:
        text = fw.string_define(self.name)
        return f"Refused: {text}" if self.refused else text


RUN, LINE = "static void run(", "static void line_done("
APPLY = "const char *settings_apply("
CHECK = "const char *settings_check("
READY, EXTEND = "static int cmd_ready(", "static int extend("
PARSE, DECIDE = "const char *strobe_ready_parse(", "strobe_ready_action_t strobe_ready_decide("
CHECK_EXTEND, CHECK_ARM = "const char *strobe_check_extend(", "const char *strobe_check_arm("
PRESENT, BALL = "watch_ball_t watch_ball_present(", "static int cmd_ball("
CAL, CALFRAMES = "const char *cal_check_request(", "static int cmd_calframes("
TRIG, STOP, DISARM = "static int cmd_trig(", "static int cmd_stop(", "static int cmd_disarm("
SET, GET, DUMP = "static int cmd_set(", "static int cmd_get(", "static int cmd_dump("

BANK = T("shot.c", READY, "Bank voltage at arm", (14, 98))
NORMAL = T("shot.c", READY, "ARMED", ("normal", 60))
NEXT_SHOT = T("settings.c", SET, "The value applies from the next shot")
NOT_WHOLE = R("settings_logic.c", APPLY, "The value must be a whole")
ARM_TIME = R("strobe_logic.c", PARSE, "The arm time")
READY_MANY = R("strobe_logic.c", PARSE, "Too many")
NOT_ARMED = R("strobe_logic.c", CHECK_EXTEND, "The strobe is not armed")
BENCH_FIXED = R("strobe_logic.c", DECIDE, "A bench arm")
STOPPED = T("shot.c", STOP, "Disarmed")
DISARMED = T("main.c", DISARM, "Disarmed")
TOO_LONG = T("cmdline.c", LINE, "Refused: The line is longer")
DUMP_TIME = T("dump.c", DUMP, "Refused: The time", (10,))


def extended(who: str, seconds: int) -> T:
    return T("shot.c", EXTEND, "%s extension", (who, seconds))


def more(seconds: int) -> T:
    return T("shot.c", EXTEND, "Automatic extensions are", (seconds,))


#: The values before the new defaults of firmware 0.15.0 (issue #625), for the warnings.
OLD = ("set club_auto 0", "set impact_margin_us 0", "set mic_wait_ms 50")
NORMAL_ARM = ("ready 60",)
BENCH_ARM = ("ready bench 60",)
GATE_ARM = ("set ball_gate 1", "ready 60")
#: The commands before, the command, ``ok``, and the texts of the firmware (one for each line).
#: A command before can be a number: this time passes, in seconds.
Case = tuple[tuple[str | float, ...], str, bool, list[T | L | D]]
CASES: list[Case] = [
    # The line reader and the console (cmdline.c)
    ((), "nonsense 1", False, [T("cmdline.c", RUN, "Refused: The command '%s'", ("nonsense",))]),
    ((), "n" * 40, False, [T("cmdline.c", RUN, "Refused: The command '%s'", ("n" * 32,))]),
    ((), "", False, [T("cmdline.c", RUN, "Refused: The request")]),
    ((), "get " + "x" * 124, False, [TOO_LONG]),
    ((), "help", True, []),
    # Commands with no arguments
    ((), "info x", False, [R("main.c", "static int cmd_info(", "The command")]),
    ((), "clock", True, []),
    ((), "clock x", False, [R("main.c", "static int cmd_clock(", "The command")]),
    ((), "status x", False, [R("main.c", "static int cmd_status(", "The command")]),
    ((), "shot x", False, [R("shot.c", "static int cmd_shot(", "The command")]),
    # get and set
    ((), "get", True, []),
    ((), "get flash_count", True, []),
    ((), "get no_such", False, [T("settings.c", GET, "Refused: The setting")]),
    ((), "get flash_count 2", False, [T("settings.c", GET, "Refused: Use")]),
    ((), "set flash_count 4", True, [L("flash_count", 4), NEXT_SHOT]),
    ((), "set flash_period_us 002000", True, [L("flash_period_us", 2000), NEXT_SHOT]),
    ((), "set watch_hz 5", True,
     [L("watch_hz", 5), T("settings.c", SET, "The value applies from the next arm")]),
    (OLD, "set club_flash_count 16", True,
     [L("club_flash_count", 16), T("settings.c", SET, "The value applies from the next arm"),
      D("CLUB_TEXT_SHORT_WAIT", refused=False)]),
    (OLD, "set club_flash_count 4", True,
     [L("club_flash_count", 4), T("settings.c", SET, "The value applies from the next arm")]),
    ((*OLD, "set club_flash_count 16",), "set mic_wait_ms 61", True,
     [L("mic_wait_ms", 61), NEXT_SHOT, D("CLUB_TEXT_SHORT_WAIT", refused=False)]),
    ((*OLD, "set club_flash_count 16"), "set mic_wait_ms 62", True,
     [L("mic_wait_ms", 62), NEXT_SHOT]),
    (OLD, "set club_auto 1", True,
     [L("club_auto", 1), T("settings.c", SET, "The value applies from the next arm"),
      D("CLUB_TEXT_AUTO_WAIT", refused=False)]),
    ((*OLD, "set club_auto 1",), "set mic_wait_ms 139", True,
     [L("mic_wait_ms", 139), NEXT_SHOT, D("CLUB_TEXT_AUTO_WAIT", refused=False)]),
    ((*OLD, "set club_auto 1",), "set mic_wait_ms 140", True, [L("mic_wait_ms", 140), NEXT_SHOT]),
    ((*OLD, "set club_auto 1", "set mic_wait_ms 140"), "set impact_margin_us 1", True,
     [L("impact_margin_us", 1), T("settings.c", SET, "The value applies from the next arm"),
      D("CLUB_TEXT_AUTO_WAIT", refused=False)]),
    (OLD, "set club_auto 2", True,
     [L("club_auto", 2), T("settings.c", SET, "The value applies from the next arm"),
      D("CLUB_TEXT_CURVE_WAIT", refused=False)]),
    ((*OLD, "set club_auto 2",), "set mic_wait_ms 173", True,
     [L("mic_wait_ms", 173), NEXT_SHOT, D("CLUB_TEXT_CURVE_WAIT", refused=False)]),
    ((*OLD, "set club_auto 2",), "set mic_wait_ms 174", True, [L("mic_wait_ms", 174), NEXT_SHOT]),
    ((*OLD, "set club_auto 2", "set mic_wait_ms 174"), "set impact_offset_mm 100", True,
     [L("impact_offset_mm", 100), NEXT_SHOT,
      D("CLUB_TEXT_CURVE_WAIT", refused=False)]),
    ((), "set mic_early_us 5000", True,
     [L("mic_early_us", 5000), T("settings.c", SET, "The value applies from the next arm")]),
    ((*OLD, "set radar_detector 0", "set club_auto 1"), "set radar_detector 1", True,
     [L("radar_detector", 1), T("settings.c", SET, "The value applies now"),
      D("CLUB_TEXT_AUTO_WAIT", refused=False)]),
    ((), "set radar_detector 0", True,
     [L("radar_detector", 0), T("settings.c", SET, "The value applies now")]),
    ((), "set club_flash_period_us 431", False,
     [R("settings_logic.c", CHECK, "club_flash_period_us must")]),
    ((), "set cal_flash_count 4", True,
     [L("cal_flash_count", 4), T("settings.c", SET, "The value applies from the next command")]),
    ((), "set radar_direction 1", True,
     [L("radar_direction", 1), T("settings.c", SET, "The value applies now")]),
    ((), "set radar_direction -2", False, [NOT_WHOLE]),
    ((), "set radar_max_hz 1249", False, [R("settings_logic.c", CHECK, "radar_max_hz must")]),
    ((), "set flash_count 17", False, [NOT_WHOLE]),
    ((), "set flash_count x", False, [NOT_WHOLE]),
    ((), "set radar_threshold x", False,
     [R("settings_logic.c", APPLY, "The value must be a decimal")]),
    ((), "set camera_sync x", False, [R("settings_logic.c", APPLY, "camera_sync")]),
    ((), "set no_such 1", False, [R("settings_logic.c", APPLY, "The setting is not")]),
    ((), "set flash_count", False, [T("settings.c", SET, "Refused: Use")]),
    # ready
    ((), "ready 60", True, [NORMAL, BANK]),
    ((), "ready bench 60", True,
     [T("shot.c", READY, "ARMED", ("bench", 60)), T("shot.c", READY, "BENCH ARM"), BANK]),
    ((), "ready auto 60", False, [R("strobe_logic.c", DECIDE, "An automatic")]),
    ((), "ready extend 60", False, [R("strobe_logic.c", DECIDE, "An extend-only")]),
    ((), "ready 601", False, [ARM_TIME]),
    ((), "ready x", False, [ARM_TIME]),
    ((), "ready 60 60", False, [READY_MANY]),
    ((), "ready auto 60 60", False, [READY_MANY]),
    (NORMAL_ARM, "ready 90", True, [extended("User", 90), more(3600)]),
    (NORMAL_ARM, "ready extend 90", True, [extended("User", 90), more(3600)]),
    ((*NORMAL_ARM, 7.5), "ready auto 90", True, [extended("Automatic", 90), more(3593)]),
    (("set auto_limit_s 20", *NORMAL_ARM, 5), "ready auto 60", True,
     [extended("Automatic", 15), T("shot.c", EXTEND, "The automatic extension ends"), more(15)]),
    (("set auto_limit_s 0", *NORMAL_ARM), "ready 90", True,
     [extended("User", 90), T("shot.c", EXTEND, "The automatic extension is off")]),
    (("set auto_limit_s 0", *NORMAL_ARM), "ready auto 90", False,
     [R("strobe_logic.c", CHECK_EXTEND, "The automatic extension is off")]),
    (("set auto_limit_s 5", *NORMAL_ARM, 6), "ready auto 90", False,
     [R("strobe_logic.c", CHECK_EXTEND, "The last user")]),
    (("set auto_limit_s 5", *NORMAL_ARM, 4.5), "ready auto 90", False,
     [R("strobe_logic.c", CHECK_EXTEND, "The automatic extension ends")]),
    (NORMAL_ARM, "ready bench 60", False, [R("strobe_logic.c", DECIDE, "The arm mode cannot")]),
    (BENCH_ARM, "ready 60", False, [BENCH_FIXED]),
    (BENCH_ARM, "ready bench 60", False, [BENCH_FIXED]),
    ((*NORMAL_ARM, "trig", "disarm"), "ready 60", False, [NOT_ARMED]),
    ((*BENCH_ARM, "trig", "disarm"), "ready 60", False, [BENCH_FIXED]),
    (("bank 12990",), "ready 60", False, [R("strobe_logic.c", CHECK_ARM, "The bank voltage is b")]),
    (("bank 15810",), "ready 60", False, [R("strobe_logic.c", CHECK_ARM, "The bank voltage is a")]),
    (("bank 15810",), "ready bench 60", False,
     [R("strobe_logic.c", CHECK_ARM, "The bank voltage is a")]),
    # stop, disarm, trig
    ((), "stop", True, [STOPPED]),
    (NORMAL_ARM, "stop", True, [STOPPED]),
    ((), "stop now", True, [STOPPED, T("shot.c", STOP, "The command")]),
    ((), "disarm", True, [DISARMED]),
    (NORMAL_ARM, "disarm now", True, [DISARMED, T("main.c", DISARM, "The command")]),
    ((), "trig", False, [R("shot.c", TRIG, "The sequencer is IDLE")]),
    (NORMAL_ARM, "trig 1", False, [R("shot.c", TRIG, "The command")]),
    (NORMAL_ARM, "trig", True, [T("shot.c", TRIG, "Manual trigger")]),
    ((*NORMAL_ARM, "trig"), "trig", False, [R("shot.c", TRIG, "A shot or")]),
    (GATE_ARM, "trig", False, [R("shot.c", TRIG, "The ball gate")]),
    # The ball gate
    ((), "ball x", False, [R("shot.c", BALL, "Use: ball")]),
    ((), "ball absent", True, [T("shot.c", BALL, "The ball gate was not")]),
    ((), "ball present", False, [R("watch_logic.c", PRESENT, "The sequencer is IDLE")]),
    (BENCH_ARM, "ball present", False, [R("watch_logic.c", PRESENT, "A bench arm")]),
    (NORMAL_ARM, "ball present", False, [R("watch_logic.c", PRESENT, "The ball gate is off")]),
    (GATE_ARM, "ball present", True,
     [T("shot.c", "static int ball_present(", "Ball gate open", (120,))]),
    ((*GATE_ARM, "ball present"), "ball present", True,
     [T("shot.c", "static int ball_present(", "The ball gate is already")]),
    ((*GATE_ARM, "ball present"), "ball absent", True, [T("shot.c", BALL, "The ball gate is c")]),
    ((*GATE_ARM, "ball present", "trig"), "ball present", False,
     [R("watch_logic.c", PRESENT, "A shot or")]),
    (NORMAL_ARM, "set watch_hz 5", False, [D("WATCH_SETTING_REFUSAL")]),
    (NORMAL_ARM, "set radar_detector 0", False, [D("RADAR_SETTING_REFUSAL")]),
    (NORMAL_ARM, "set club_flash_count 1", False, [D("CLUB_SETTING_REFUSAL")]),
    (NORMAL_ARM, "set impact_offset_mm 60", True, [L("impact_offset_mm", 60), NEXT_SHOT]),
    ((*NORMAL_ARM, "trig"), "set impact_offset_mm 60", False, [D("OFFSET_SETTING_REFUSAL")]),
    (NORMAL_ARM, "set mic_early_us 5000", False, [D("CLUB_SETTING_REFUSAL")]),
    # calframes
    ((), "calframes 1", False, [R("cal_logic.c", CAL, "The sequencer is IDLE")]),
    ((), "calframes 9", False, [R("cal_logic.c", CAL, "The number of")]),
    ((), "calframes 1 2", False, [R("shot.c", CALFRAMES, "Too many")]),
    (BENCH_ARM, "calframes", False, [R("cal_logic.c", CAL, "A bench arm")]),
    (NORMAL_ARM, "calframes", False, [R("cal_logic.c", CAL, "The ball gate is off")]),
    (GATE_ARM, "calframes 2", True,
     [T("shot.c", CALFRAMES, "Calibration frames", (2, 8, 40, 1500))]),
    # dump
    ((), "dump 5", True, [T("dump.c", DUMP, "Dump %u", (1, 5))]),
    ((), "dump 11", False, [DUMP_TIME]),
    ((), "dump x", False, [DUMP_TIME]),
    ((), "dump 1 2", False, [T("dump.c", DUMP, "Refused: Use")]),
    (("dump runs",), "dump 1", False, [T("dump.c", DUMP, "Refused: A dump")]),
]  # fmt: skip


def simulator_ack(before: tuple[str | float, ...], command: str) -> Json:
    """The ack of the simulated controller, in the state after the commands ``before``."""
    rig = Rig(gate=False, arm=None)
    for step in before:
        if isinstance(step, int | float):
            rig.clock.us += round(step * 1e6)
        elif step.startswith("bank "):
            rig.ctl.bank_mv = int(step.removeprefix("bank "))
        elif step == "dump runs":
            rig.ctl.dump_active = True
        else:
            assert rig.ask(step)["ok"], step
    return rig.ask(command)


@pytest.fixture(scope="module")
def acks() -> list[Json]:
    """The acks of the simulated controller for ``CASES``."""
    return [simulator_ack(before, command) for before, command, _, _ in CASES]


def ack_differences(fw: FirmwareSource, acks: list[Json]) -> list[str]:
    out = []
    for (_, command, ok, texts), ack in zip(CASES, acks, strict=True):
        long = len(command) > 120
        word = "" if long or not command else command.split()[0][:32]
        try:
            text = "\n".join(t.text(fw) for t in texts)
        except (KeyError, TypeError) as exc:
            out.append(f"{command!r}: {exc}")
            continue
        got = (ack["cmd"], ack["ok"], ack["text"])
        if got != (word, ok, text):
            out.append(f"{command!r}: firmware {(word, ok, text)}, simulator {got}")
    return out


def test_the_acks_of_the_simulator_are_those_of_the_firmware_source(acks: list[Json]) -> None:
    assert ack_differences(FirmwareSource(TEXTS), acks) == []


def _parts() -> list[T]:
    return sorted({t for *_, texts in CASES for t in texts if isinstance(t, T)}, key=repr)


@pytest.mark.parametrize("part", _parts(), ids=lambda t: f"{t.function.split()[-1]}{t.start}")
def test_a_change_of_a_text_of_an_ack_is_found(part: T, acks: list[Json]) -> None:
    """Each text of ``CASES``: one more word at its end in the firmware source (in memory)."""
    text = TEXTS[part.file]
    begin = text.index(part.function)
    while text[text.index(")", begin) :].lstrip(")").lstrip().startswith(";"):  # a declaration
        begin = text.index(part.function, begin + 1)
    at = text.index(f'"{part.start}', begin) + 1 + len(part.start)
    changed = FirmwareSource(TEXTS | {part.file: text[:at] + " NEW" + text[at:]})
    assert ack_differences(changed, acks)


#: The commands that this file does not compare, with the reason.
NOT_COMPARED = {
    "radar", "flash", "arm", "pins", "bank", "hold", "flashtest", "selftest",  # firmware only
}  # fmt: skip


def test_each_command_of_the_firmware_is_known() -> None:
    fw = FirmwareSource(TEXTS)
    names = {
        name for text in fw.texts.values() for name in re.findall(r'\.command = "(\w+)"', text)
    }
    assert NOT_COMPARED == set(controller.FIRMWARE_COMMANDS) <= names
    compared = {command.split()[0] for _, command, _, _ in CASES if command}
    assert names - NOT_COMPARED <= compared
    for name in NOT_COMPARED:
        ack = simulator_ack((), f"{name} 1")
        assert (ack["cmd"], ack["ok"], ack["text"]) == (
            name,
            False,
            controller.FIRMWARE_ONLY % name,
        )


def test_a_request_line_that_is_not_correct() -> None:
    """cmdline.c ``line_done``: the ack or the console text of a line, as the firmware does it."""
    fw = FirmwareSource(TEXTS)
    long, bad = TOO_LONG.text(fw), fw.literal("cmdline.c", LINE, "Refused: A request")
    empty = fw.literal("cmdline.c", RUN, "Refused: The request")

    def ack(req: int, text: str) -> str:
        return dumps_record({"t": "ack", "req": req, "cmd": "", "ok": False, "text": text})

    for line, answer in {
        "@9": [ack(9, empty)],
        "@9   ": [ack(9, empty)],
        "@12 " + "x" * 124: [ack(12, long)],
        "@12 " + " " * 124: [ack(12, long)],
        "@x " + "x" * 125: [long],
        "x" * 128: [long],
        "@": [bad],
        "@0 stop": [bad],
        "@1000000 stop": [bad],
        "@5stop": [bad],
        "": [],
        "   ": [],
    }.items():
        rig = Rig(gate=False, arm=None)
        rig.ctl.handle_line(line)
        assert rig.out.lines == answer, line
    rig = Rig(gate=False, arm=None)
    rig.ctl.handle_line("@12 " + "x" * 123)  # 127 characters
    assert rig.out.records()[0]["cmd"] == "x" * 32


def test_the_simulator_ignores_the_control_characters_that_the_firmware_ignores() -> None:
    """cmdreq.c ``edit``: a tab is not a space. Backspace, Ctrl-C and the escape sequences are the
    line editor of the firmware, which the simulator does not have."""
    ignored = [chr(c) for c in range(0x20) if chr(c) not in "\x03\x08\n\r\x1b"]
    rig = Rig(gate=False, arm=None)
    unknown = FirmwareSource(TEXTS).literal("cmdline.c", RUN, "Refused: The command '%s'")
    before = dict(rig.ctl.settings)
    for c in ignored:
        ack = rig.ask(f"set{c}flash_count{c}4")
        assert (ack["cmd"], ack["ok"]) == ("setflash_count4", False), repr(c)
        assert ack["text"] == unknown % "setflash_count4"
        assert rig.ctl.settings == before
        assert rig.ask(f"{c}set flash_{c}count 4{c}")["ok"], repr(c)
        assert rig.ctl.settings["flash_count"] == 4
        rig.ctl.settings["flash_count"] = before["flash_count"]
    # They are not in the length of the line, and a line of only these characters is empty.
    assert rig.ask("clock" + "\t" * 200)["ok"]
    rig.out.lines.clear()
    rig.ctl.handle_line("\t\t")
    assert rig.out.lines == []


def test_help_with_a_wrong_argument_is_refused() -> None:
    """The command ``help`` of ESP-IDF 5.5 (components/console/commands.c ``help_command``): it
    returns 1 for a name that is not a command and for a second name. Its texts are only on the
    console."""
    fw = FirmwareSource(TEXTS)
    names = {
        name for text in fw.texts.values() for name in re.findall(r'\.command = "(\w+)"', text)
    }
    good = ["help", "help help", *(f"help {name}" for name in sorted(names))]
    good += ["help -v 0", "help -v1", "help --verbose 1", "help --verbose=0 set"]
    bad = ["help nonsense", "help set get", "help SET", "help -v 2", "help -v", "help -x"]
    for command in (*good, *bad):
        ack = simulator_ack((), command)
        assert (ack["cmd"], ack["ok"], ack["text"]) == ("help", command in good, ""), command
    # A command that the firmware of an older protocol does not have.
    for proto, known in ((5, False), (6, True)):
        assert Rig(gate=False, arm=None, proto=proto).ask("help calframes")["ok"] is known


# --- Behaviour of the simulator that no text of an ack shows ----------------------------------


def _ignored_triggers(rig: Rig) -> int:
    """The line of the command ``shot``."""
    found = re.search(r"^Ignored triggers +(\d+)$", rig.ask("shot")["text"], re.M)
    assert found is not None
    return int(found.group(1))


def test_a_trig_in_a_shot_or_the_lockout_is_counted() -> None:
    """shot.c ``cmd_trig``: it adds 1 to ``s_ignored`` when the state is not IDLE and not READY.
    The trigger is not in the list ``ignored`` of a dump."""
    body = FirmwareSource(TEXTS).body("shot.c", TRIG)
    assert re.search(
        r"if \(st != SQ_READY\) \{\s*atomic_fetch_add\(&s_ignored, 1\);\s*return", body
    )
    rig = Rig(gate=False, arm=None)
    assert not rig.ask("trig")["ok"] and _ignored_triggers(rig) == 0  # IDLE: refused, no count
    assert rig.ask("ready 60")["ok"] and rig.ask("trig")["ok"]
    assert (rig.ctl.seq, _ignored_triggers(rig)) == ("shot", 0)
    assert not rig.ask("trig")["ok"] and _ignored_triggers(rig) == 1
    while rig.ctl.seq == "shot":
        rig.run(1000)
    (shot,) = [r for r in rig.out.records() if r["t"] == "shot"]
    assert (rig.ctl.seq, shot["ignored_triggers"]) == ("lockout", 1)
    assert not rig.ask("trig")["ok"] and _ignored_triggers(rig) == 2
    assert not rig.ctl._ignored
    while rig.ctl.seq == "lockout":
        rig.run(1000)
    assert rig.ask("trig")["ok"] and _ignored_triggers(rig) == 2


class _FaultAfter(Lines):
    """An output that gives a fault of the strobe monitor directly after a line of a dump."""

    def __init__(self, last: str) -> None:
        super().__init__()
        self.last, self.fault = last, lambda: None

    def send_dump(self, line: str, kind: str, cancel: Callable[[], bool]) -> bool:
        super().send_dump(line, kind, cancel)
        raw = json.loads(line[1:])
        if kind == self.last and raw.get("seq", 0) + 1 == raw.get("of", 1):
            self.fault()
        return True


@pytest.mark.parametrize("last", ["dump_radar", "dump_det", "dump_gated"])
def test_a_fault_after_the_last_line_of_a_dump_stops_it(last: str) -> None:
    """dump.c ``run_dump``: ``check_continue`` comes one more time after the last detector line,
    before the ``dump_gated`` record. A fault after that record does not stop the dump."""
    body = FirmwareSource(TEXTS).body("dump.c", "static void run_dump(")
    end = body[body.index("det_sent++") : body.index("linkf_dump_gated(")]
    assert "reason = check_continue(rq);" in end
    rig = Rig(gate=False, arm=None)
    rig.out = rig.ctl.output = _FaultAfter(last)  # type: ignore[assignment]
    rig.out.fault = rig.ctl.inject_fault  # type: ignore[attr-defined]
    assert rig.ask("ready 60")["ok"] and rig.ask("dump 1")["ok"]
    limit = time.monotonic() + 30
    while rig.ctl.dump_active:
        assert time.monotonic() < limit, "the dump did not end"
        time.sleep(0.005)
    records = rig.out.records()
    head, done = (next(r for r in records if r["t"] == t) for t in ("dump", "dump_end"))
    assert done["radar_chunks"] == head["radar"]["chunks"] > 0
    assert done["det_chunks"] == (0 if last == "dump_radar" else head["det"]["chunks"])
    complete = last == "dump_gated"
    assert [r["t"] for r in records].count("dump_gated") == complete
    reason = None if complete else controller.DUMP_FAULT
    assert (done["complete"], done["reason"]) == (complete, reason)


def test_the_limits_of_the_bank_voltage_are_permitted() -> None:
    """strobe_logic.c ``strobe_check_arm``: refused above the maximum and, for a normal arm,
    below the minimum. The two limits themselves are permitted."""
    fw = FirmwareSource(TEXTS)
    body = fw.body("strobe_logic.c", CHECK_ARM)
    assert re.findall(r"bank_mv\s*([<>]=?)\s*(\w+)", body) == [
        (">", "STROBE_BANK_MAX_MV"), ("<", "STROBE_BANK_NORMAL_MIN_MV"),
    ]  # fmt: skip
    high, low = int(fw.define("STROBE_BANK_MAX_MV")), int(fw.define("STROBE_BANK_NORMAL_MIN_MV"))
    for mv, normal, bench in (
        (low - 1, False, True), (low, True, True), (high, True, True), (high + 1, False, False),
    ):  # fmt: skip
        for command, ok in (("ready 60", normal), ("ready bench 60", bench)):
            assert simulator_ack((f"bank {mv}",), command)["ok"] is ok, (mv, command)


def test_the_answers_to_a_person_have_the_values() -> None:
    """With no request number, ``get`` and ``clock`` answer with text (settings.c, main.c)."""
    rig = Rig(gate=False, arm=None)
    rig.ctl.handle_line("get lockout_ms")
    assert rig.out.lines == [cfg.SPEC_BY_NAME["lockout_ms"].table_line(500)]
    rig.out.lines.clear()
    rig.ctl.handle_line("get")
    assert len(rig.out.lines) == len(cfg.specs())
    rig.out.lines.clear()
    rig.ctl.handle_line("clock")
    text = FirmwareSource(TEXTS).literal("main.c", "static int cmd_clock(", "esp_timer")
    assert rig.out.lines == [text.replace("%lld", str(rig.clock.us))]
    rig.out.lines.clear()
    rig.ctl.handle_line("@1 help")  # controller-link.md 7.10: not in the ack
    assert rig.out.lines[0].startswith("Simulated commands") and rig.out.records()[0]["text"] == ""


# --- The ack texts that the app reads (core/arm.py) -------------------------------------------


def _is_extension(text: str) -> bool:
    return arm._EXTENSION.search(text) is not None


def _firmware_arm_texts(fw: FirmwareSource) -> dict[str, str]:
    """The complete answers of the firmware to the forms of ``ready``. An extension has each
    line that ``extend`` can print, in the sequence of the source: the app must find the granted
    time and not a different time of the answer."""
    armed, bench, _ = fw.printed("shot.c", READY)
    first, *others = fw.printed("shot.c", EXTEND)
    rest = "".join(others) % 3599
    return {
        "ready 41": armed % ("normal", 41),
        "ready bench 41": armed % ("bench", 41) + bench,
        "ready extend 41": first % ("User", 41) + rest,
        "ready auto 41": first % ("Automatic", 41) + rest,
    }


def test_the_app_reads_the_answers_of_the_firmware_to_ready() -> None:
    texts = _firmware_arm_texts(FirmwareSource(TEXTS))
    assert {c: arm.granted_seconds(t) for c, t in texts.items()} == dict.fromkeys(texts, 41)
    # An extension and an arm from IDLE must look different (the arm manager stops an arm that
    # it did not ask for).
    assert [c for c, t in texts.items() if _is_extension(t)] == ["ready extend 41", "ready auto 41"]
    words = FirmwareSource(TEXTS).body("shot.c", EXTEND)
    assert 'user ? "User" : "Automatic"' in words


@pytest.mark.parametrize(
    ("before", "command", "extension"),
    [
        ((), "ready 41", False),
        ((), "ready bench 41", False),
        (NORMAL_ARM, "ready 41", True),
        (NORMAL_ARM, "ready extend 41", True),
        (NORMAL_ARM, "ready auto 41", True),
        (("set auto_limit_s 41", *NORMAL_ARM), "ready auto 600", True),
    ],
)
def test_the_app_reads_the_answers_of_the_simulator_to_ready(
    before: tuple[str, ...], command: str, extension: bool
) -> None:
    ack = simulator_ack(before, command)
    assert ack["ok"] and arm.granted_seconds(ack["text"]) == 41
    assert _is_extension(ack["text"]) is extension
