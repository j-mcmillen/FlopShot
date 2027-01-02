"""The simulated controller agrees with the firmware source (issue #356).

The host tests use the simulated controller, so a difference hides a fault. This module reads
``software/firmware/main`` as text (``firmware_source.py``) and compares the settings, the
limits, the constants and the console texts with ``flopshot.sim``. If a test here fails after a
change of the firmware, change the simulator (and controller-link.md), not the test.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

import pytest
from firmware_source import FirmwareSource, Setting, read_texts

from flopshot.firmware.update import STROBE_FREE, parse_state
from flopshot.link import protocol
from flopshot.sim import calframes, console, controller, radar, records
from flopshot.sim import settings as cfg
from flopshot.sim.controller import SimController
from flopshot.sim.output import SimFaults, SimOutput

TEXTS = read_texts()

#: Each constant of the firmware (a ``#define`` name) and the value of the host.
CONSTANTS: dict[str, float] = {
    # strobe_logic.h
    "STROBE_COUNT_MAX": cfg.MAX_FLASHES,
    "STROBE_GAP_MIN_US": cfg.MIN_GAP_US,
    "STROBE_SEQUENCE_MAX_US": cfg.MAX_SEQUENCE_US,
    "STROBE_ARM_DEFAULT_S": controller.DEFAULT_ARM_S,
    "STROBE_ARM_MIN_S": controller.MIN_ARM_S,
    "STROBE_ARM_MAX_S": controller.MAX_ARM_S,
    "STROBE_BANK_NORMAL_MIN_MV": controller.NORMAL_BANK_MV[0],
    "STROBE_BANK_MAX_MV": controller.NORMAL_BANK_MV[1],
    "STROBE_BANK_LOW_FAULT_MV": console.BANK_LOW_FAULT_MV,
    "STROBE_BANK_EMPTY_MV": console.BANK_EMPTY_MV,
    "STROBE_BENCH_DROP_MIN_MV": console.BENCH_DROP_MIN_MV,
    "STROBE_BENCH_DROP_PERCENT": console.BENCH_DROP_PERCENT,
    # 0.8.0, rule R14 (issue #132)
    "STROBE_CAL_PERIOD_MIN_US": calframes.CAL_PERIOD_MIN_US,
    "STROBE_CAL_WINDOW_US": calframes.CAL_WINDOW_US,
    "STROBE_CAL_WINDOW_MAX": calframes.CAL_WINDOW_MAX,
    # 0.10.0, rule R15 (issue #506)
    "STROBE_SHOT_WINDOW_US": records.SHOT_WINDOW_US,
    "STROBE_SHOT_WINDOW_MAX": records.SHOT_WINDOW_MAX,
    # cal_logic.h
    "CAL_FRAMES_MAX": calframes.CAL_FRAMES_MAX,
    "CAL_FRAME_PERIOD_US": calframes.CAL_FRAME_PERIOD_US,
    "CAL_FRAME_LATE_MAX_US": calframes.CAL_FRAME_LATE_MAX_US,
    "CAL_FLASH_MARGIN_US": calframes.CAL_FLASH_MARGIN_US,
    "CAL_FLASH_WAIT_MAX_US": calframes.CAL_FLASH_WAIT_MAX_US,
    # watch_logic.h
    "WATCH_LIT_SPACING_MIN_US": cfg.MIN_FLASH_SPACING_US,
    # shot.c
    "SPIN_US": records.SPIN_US,
    "CLOSE_EXTRA_US": records.CLOSE_EXTRA_US,
    "WATCH_LEAD_US": controller.WATCH_START_DELAY_US,
    "RADAR_GATED_HOLDOFF_US": controller.RADAR_GATED_HOLDOFF_US,
    # settings.c, evring.h, dump.h, link_fmt.h
    "EVRING_N": controller.EVENT_RING,
    "DUMP_SECONDS_MAX": controller.DUMP_MAX_S,
    "DUMP_SECONDS_DEFAULT": controller.DUMP_DEFAULT_S,
    "DUMP_MIC_MAX": controller.DUMP_MIC_MAX,
    "DUMP_IGNORED_MAX": controller.DUMP_IGNORED_MAX,
    "DUMP_SHOTS_MAX": controller.DUMP_SHOTS_MAX,
    "DUMP_GATED_MAX": controller.DUMP_GATED_MAX,
    "LINK_PROTO": controller.PROTO,
    "LINK_RADAR_CHUNK": records.CHUNK,
    "LINK_DET_CHUNK": records.DET_CHUNK,
    # radar.h, radar_dsp.h
    "RADAR_RING_S": controller.RING_S,
    "RADAR_FS_HZ": radar.FS,
    "RADAR_BLOCK_FRAMES": radar.BLOCK,
    # cmdreq.h
    "CMDREQ_LINE_MAX": controller.MAX_LINE,
    # settings.h, 0.11.0 (issue #413)
    "RADAR_BAND_MIN_HZ": cfg.MIN_BAND_HZ,
    "CMDREQ_TEXT_MAX": controller.MAX_ACK_TEXT,
    "CMDREQ_REQ_MIN": protocol.REQUEST_MIN,
    "CMDREQ_REQ_MAX": protocol.REQUEST_MAX,
}
#: Protocol 9 (issue #286).
CONSTANTS |= {
    "CLUB_AUTO_WAIT_MS": cfg.CLUB_AUTO_WAIT_MS,
    # 0.14.0 (issue #546)
    "CLUB_CURVE_WAIT_US": records.CLUB_CURVE_WAIT_US,
    "CLUB_CURVE_PASS_MAX_MS": cfg.CLUB_CURVE_PASS_MAX_MS,
    "CLUB_CURVE_CMPS_MIN": cfg.CLUB_CURVE_CMPS_MIN,
    "CLUB_EARLY_HOLDOFF_US": records.CLUB_EARLY_HOLDOFF_US,
    "CLUB_SPEED_WAIT_US": records.CLUB_SPEED_WAIT_US,
    "RADAR_CLUB_RATIO": records.CLUB_RATIO,
    # 0.16.0 (issue #690)
    "CLUB_CURVE_FAST_CMPS": records.CLUB_CURVE_FAST_CMPS,
    "CLUB_CURVE_STALE_US": records.CLUB_CURVE_STALE_US,
    "CLUB_FAST_PATH_MM": records.CLUB_FAST_PATH_MM,
}
#: Constants of the host in a different unit: the expression of the firmware.
EXPRESSIONS: dict[str, float] = {
    "READY_POLL_MS * 1000": records.LOCKOUT_POLL_US,
    "SETTINGS_IDLE_WAIT_MS": controller.SET_IDLE_WAIT_S * 1000,
    "STROBE_TAIL_TICKS / STROBE_TICKS_PER_US": records.TAIL_US,
    "RADAR_BLOCK_FRAMES * 1000000 / RADAR_FS_HZ": 5000,
    # club_logic.h, 0.12.0 (issue #504)
    "STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US": cfg.CLUB_GAP_US,
}
STRING_DEFINES = {
    "FW_VERSION": controller.FW_VERSION.removesuffix("-sim"),
    "WATCH_SETTING_REFUSAL": cfg.WATCH_IDLE_ONLY.removeprefix("Refused: "),
    "RADAR_SETTING_REFUSAL": cfg.RADAR_IDLE_ONLY.removeprefix("Refused: "),
    "CLUB_SETTING_REFUSAL": cfg.CLUB_IDLE_ONLY.removeprefix("Refused: "),
    "OFFSET_SETTING_REFUSAL": cfg.OFFSET_IN_SHOT.removeprefix("Refused: "),
    "CLUB_TEXT_NO_EDGE": records.CLUB_NO_EDGE,
    "CLUB_TEXT_MIC_OFF": records.CLUB_MIC_OFF,
    "CLUB_TEXT_SHORT_WAIT": cfg.CLUB_SHORT_WAIT,
    "CLUB_TEXT_AUTO_WAIT": cfg.CLUB_AUTO_WAIT,
    "CLUB_TEXT_CURVE_WAIT": cfg.CLUB_CURVE_WAIT,
}
#: Texts of the simulator that are complete string literals of the firmware.
TEXT_LITERALS = [
    cfg.NOT_KNOWN,
    cfg.NOT_WHOLE,
    cfg.NOT_DECIMAL,
    cfg.NOT_SYNC,
    cfg.BAD_COUNT,
    cfg.BAD_GAP,
    cfg.BAD_CLUB_GAP,
    cfg.BAD_LENGTH,
    cfg.BAD_WATCH_RATE,
    cfg.BAD_BAND,
    "Refused: Use: set <name> <value>.\n",
    "Use: ball, ball present or ball absent.",
    "The command 'status' has no arguments.",
    "The command 'shot' has no arguments.",
    records.SHUTTER_TIMEOUT_TEXT,
    records.SHOT_BUDGET,
    controller.REASON_STOP,
    controller.REASON_STOP_SHOT,
    controller.REASON_GATE.removeprefix("Refused: "),
    # Issue #429: the reasons of the 'dump_end' record. ``test_firmware_contract.py`` compares
    # the texts of the acks.
    controller.DUMP_FAULT,
    controller.DUMP_OVERWRITTEN,
    # 0.7.0, issue #50: the refusal of 'ready extend' in IDLE (strobe_logic.c).
    controller.REASON_EXTEND_ONLY.removeprefix("Refused: "),
    # 0.8.0, issue #132: rule R14 (strobe_logic.c), the command 'calframes' (cal_logic.c, shot.c)
    # and the reasons of the 'cal' end record (shot.c).
    calframes.FLASH_MODE,
    calframes.FLASH_BUSY,
    calframes.FLASH_GAP,
    calframes.FLASH_PERIOD,
    calframes.FLASH_WINDOW,
    calframes.REQUEST_NUMBER,
    calframes.REQUEST_USAGE,
    calframes.REQUEST_IDLE,
    calframes.REQUEST_BENCH,
    calframes.REQUEST_MODE,
    calframes.REQUEST_NO_GATE,
    calframes.REQUEST_GATE_OPEN,
    calframes.REQUEST_SHOT,
    calframes.REQUEST_BUSY,
    calframes.REQUEST_LEFT,
    calframes.REQUEST_NONE_LEFT,
    calframes.ANSWER + "\n",
    "Refused: " + calframes.REQUEST_SETTINGS + "%s\n",
    calframes.END_LATE,
    calframes.END_REFUSED,
    calframes.END_NOT_READY,
    calframes.FLASH_NEAR,
]
#: The refusals of ``dump`` that the simulator gives. The firmware makes the limit of the time
#: from ``DUMP_SECONDS_MAX``: the test compares the text that the console sends.
DUMP_TEXTS = [
    "Refused: Use: dump [seconds].\n",
    controller.REASON_DUMP_TIME + "\n",
    controller.REASON_DUMP_BUSY + "\n",
]
#: The number arguments of the simulator: the function of the firmware and its limits.
NUMBER_RANGES = {
    ("strobe_logic.c", "const char *strobe_ready_parse"): (
        controller.MIN_ARM_S,
        controller.MAX_ARM_S,
    ),
    ("dump.c", "static int cmd_dump"): (1, controller.DUMP_MAX_S),
}
#: The words of the forms of ``ready`` and the kind that the parser gives for each.
READY_KINDS = {
    "bench": "STROBE_READY_BENCH",
    "auto": "STROBE_READY_AUTO",
    "extend": "STROBE_READY_EXTEND",
}
#: The line of ``ball`` that the simulator never gives: it has no refused watch flash.
NOT_IN_THE_SIMULATOR = {"Watch flash refused  %u times. Last reason: %s"}

#: The names of the strobe states (strobe.c ``strobe_get_status``).
STROBE_STATES = {
    "NULL": "not started",  # the strobe module did not start
    "ST_DISARMED": "disarmed",
    "ST_ARMED": "armed",
    "ST_SELFTEST": "self test",
    "default": "fault",
}
#: The strobe states in which the firmware update may start (the keys of ``STROBE_STATES``).
UPDATE_STATES = ("NULL", "ST_DISARMED", "default")
MODES = {"STROBE_MODE_NORMAL": "normal", "STROBE_MODE_BENCH": "bench", "default": "none"}

#: The lines of ``status`` in the sequence of the firmware: the function that prints, the text
#: (without the line end) and the value.
STATUS_ROWS: list[tuple[str, ...]] = [
    ("cmd_printf", console.STATUS_FORMATS["state"], "st.state"),
    ("cmd_printf", console.STATUS_FORMATS["mode"], "strobe_mode_name(st.mode)"),
    ("cmd_printf", console.STATUS_FORMATS["seconds"], "st.seconds_left"),
    ("cmd_printf", console.STATUS_FORMATS["user"], "st.since_user_s"),
    ("print_volts", console.STATUS_VOLT_LABELS["bank"], "st.bank_mv"),
    ("print_volts", console.STATUS_VOLT_LABELS["recorded"], "st.recorded_mv"),
    ("print_volts", console.STATUS_VOLT_LABELS["low"], "st.low_limit_mv"),
    ("cmd_printf", console.STATUS_FORMATS["no_low"]),
    ("cmd_printf", console.STATUS_FORMATS["flashes"], "st.flashes"),
    ("cmd_printf", console.STATUS_FORMATS["shot_used"], "st.shot_used"),
    ("cmd_printf", console.STATUS_FORMATS["fault"], "st.last_fault"),
    # The simulator does not give this line: it has no latched fault.
    ("cmd_printf", "A fault is latched. Restart the controller before you arm again."),
    ("shot_print_ball",),  # the lines of 'ball' (firmware 0.5.0 and later)
]


def _formats(fw: FirmwareSource, file: str, function: str) -> list[str]:
    """The lines of a function, as Python formats (``%lld`` is ``%d``), sorted."""
    texts = "".join(re.sub(r"%(\+?)lld", r"%\1d", t) for t in fw.printed(file, function))
    return sorted(set(texts.splitlines()) - NOT_IN_THE_SIMULATOR)


def _settings(specs: tuple[cfg.SettingSpec, ...]) -> list[Setting]:
    out = []
    for s in specs:
        if s.choices is not None:
            out.append(Setting(s.name, "sync", 0, 1, str(s.default), s.unit, s.help))
        else:
            assert s.limits is not None
            kind = "float" if s.kind is not int else "i32" if s.limits[0] < 0 else "u32"
            out.append(Setting(s.name, kind, *s.limits, s.default, s.unit, s.help))
    return out


def _ready_wiring(fw: FirmwareSource, parse: str) -> list[str]:
    """The path from the text of ``ready`` to the strobe module. No host test compiles
    ``shot.c`` (it needs ESP-IDF), thus these lines are compared as text. A wrong kind for the
    word ``extend`` arms the strobe in IDLE (issue #50)."""
    out = []
    kinds = re.findall(r'strcmp\(argv\[1\], "([^"]*)"\) == 0\) \{\s*\*kind = (\w+);', parse)
    if dict(kinds) != READY_KINDS or len(kinds) != len(READY_KINDS):
        out.append(f"kinds of 'ready' in the parser: {kinds!r}, not {READY_KINDS!r}")
    ready = fw.body("shot.c", "static int cmd_ready")
    if ready.count("strobe_ready_parse(argc, argv, &kind, &seconds);") != 1:
        out.append("'ready' does not use the parser strobe_ready_parse()")
    if re.search(r"\bargv\[|\bstrcmp\s*\(", ready):
        out.append("'ready' reads its arguments itself, not only with the parser")
    if re.findall(r"\bkind\s*=(?!=)\s*(\w+)", ready) != ["STROBE_READY_NORMAL"]:
        out.append("'ready' changes the kind of the parser")
    if ready.count("strobe_ready_decide(s_state == SQ_IDLE, s_ready_mode, kind, &why);") != 1:
        out.append("'ready' does not use the decision strobe_ready_decide()")
    extend = fw.body("shot.c", "static int extend")
    if (
        extend.count("bool user = (kind != STROBE_READY_AUTO);") != 1
        or extend.count("strobe_extend(seconds, user, s.auto_limit_s, &granted);") != 1
    ):
        out.append("user extension of 'ready': not each kind other than STROBE_READY_AUTO")
    return out


#: The end of ``strobe_cal_flash``: the start of a sequence goes into the state of rule R14 only
#: after its transmission, and each sequence does it.
R14_RECORD = """why = transmit_locked(n, duration_us);
    }
    if (why == NULL) {
        s_flashes += count;
        int64_t start_us = s_tx_done_us - duration_us;
        if (s_cal_n == STROBE_CAL_WINDOW_MAX) {
            memmove(&s_cal_start_us[0], &s_cal_start_us[1],
                    (STROBE_CAL_WINDOW_MAX - 1) * sizeof(s_cal_start_us[0]));
            s_cal_n--;
        }
        s_cal_start_us[s_cal_n++] = start_us;"""


def _r14_state(fw: FirmwareSource) -> list[str]:
    """The state of rule R14 in ``strobe.c``. No host test compiles this file (it needs ESP-IDF),
    thus its lines are compared as text. Only ``strobe_cal_flash`` changes the start times: a
    disarm, a fault or a new arm that clears them gives a new budget (issue #132)."""

    def joined(text: str) -> str:
        return re.sub(r"\s+", " ", text)

    out = []
    text, flash = joined(fw.texts["strobe.c"]), joined(fw.body("strobe.c", "*strobe_cal_flash("))
    check = re.search(r"why = strobe_check_cal_flash\([^;]*;", flash)
    if check is None or not check.group(0).endswith("s_cal_start_us, s_cal_n);"):
        out.append("strobe_cal_flash() does not decide with the state of rule R14")
    record = joined(R14_RECORD)
    if flash.count(record) != 1 or (check and check.start() > flash.index(record)):
        out.append("strobe_cal_flash() does not record the start of each sequence (rule R14)")
    others = {
        "strobe_cal_flash()": flash.replace(record, "").replace(
            check.group(0) if check else "", ""
        ),
        "a different function": text.replace(flash, "")
        .replace("static int64_t s_cal_start_us[STROBE_CAL_WINDOW_MAX];", "", 1)
        .replace("static uint32_t s_cal_n;", "", 1)
        .replace("strobe_cal_in_window(s_cal_start_us, s_cal_n, esp_timer_get_time());", "", 1),
    }
    for where, rest in others.items():
        if re.search(r"\bs_cal_(?:n|start_us)\b", rest):
            out.append(f"the state of rule R14 has one more use in {where}")
    return out


#: The state of rule R15 in ``strobe.c`` (issue #506): each use of it, in the sequence of the file.
R15_USES = [
    "static int64_t s_shot_start_us[STROBE_SHOT_WINDOW_MAX];",
    "static uint32_t s_shot_n;",
    "why = strobe_check_shot_flash(count, period_us, esp_timer_get_time(), s_shot_start_us, "
    "s_shot_n);",
    "s_shot_n = strobe_shot_record(s_shot_start_us, s_shot_n, count, period_us, "
    "s_tx_done_us - duration_us);",
    "st->shot_used = strobe_shot_in_window(s_shot_start_us, s_shot_n, esp_timer_get_time());",
]


def _r15_state(fw: FirmwareSource) -> list[str]:
    """The state of rule R15 in ``strobe.c``, compared as text as that of rule R14. Only
    ``strobe_flash`` changes the start times, and only after the transmission."""
    text = re.sub(r"\s+", " ", fw.texts["strobe.c"])
    flash = re.sub(r"\s+", " ", fw.body("strobe.c", "*strobe_flash("))
    check, record = R15_USES[2], R15_USES[3]
    places = [
        flash.find(t)
        for t in (
            f"if (why == NULL) {{ {check}",
            "why = transmit_locked(n, duration_us);",
            f"if (why == NULL) {{ s_flashes += count; {record}",
        )
    ]
    out = []
    if -1 in places or places != sorted(places):
        out.append("strobe_flash() does not decide, transmit and record with rule R15")
    for use in R15_USES:
        text = text.replace(use, "", 1)
    if re.search(r"\bs_shot_(?:n|start_us)\b", text):
        out.append("the state of rule R15 has one more use")
    return out


#: The lines of ``shot.c`` that the calibration frames need (issue #132): the function, the text
#: and what it does.
CAL_LINES = [
    ("static void cal_frames_task", "} if (why == NULL) { why = cal_abort_why(); } "
     "atomic_store(&s_creq, CREQ_NONE); link_cal_end(q.cal, frames, flashes, "
     "why == NULL && lit, why);", "a halt in the last frame is in the 'cal' end record"),
    ("static void cal_frames_task", 'watch_stop("calibration"); } '
     "send_state_if_changed(LINK_GATE_CLOSED, false);", "the 'state' record before the frames"),
    ("static void cal_frames_task", "cal_start_us(esp_timer_get_time() + WATCH_LEAD_US, "
     "s_c_have_cam, s_c_last_cam_us, s_w_have_cam, s_w_last_cam_us, s_w_period_us);",
     "frame 0 comes one watch period after the last watch frame"),
    ("static void watch_start", "cal_watch_start_us(esp_timer_get_time() + WATCH_LEAD_US, "
     "s_c_have_cam, s_c_last_cam_us, s_w_period_us);",
     "the watch frames start one watch period after the last calibration frame"),
    ("static void watch_frame", "int64_t t_cam = camera_trigger(s.trigger_high_us); "
     "s_w_have_cam = true; s_w_last_cam_us = t_cam;", "the time of the last watch frame"),
    ("static const char *cal_frame(", "if (cal_frame_too_late(k, due_us, esp_timer_get_time()))",
     "the limit of a late frame"),
]  # fmt: skip


def _cal_wiring(fw: FirmwareSource) -> list[str]:
    """No host test compiles ``shot.c`` (it needs ESP-IDF): these lines are compared as text."""
    return [
        f"calibration frames of shot.c: {what}: the text is not there"
        for function, text, what in CAL_LINES
        if text not in re.sub(r"\s+", " ", fw.body("shot.c", function))
    ]


def differences(fw: FirmwareSource) -> list[str]:
    """Each difference between the firmware source and the simulator, in words."""
    out: list[str] = []

    def compare(what: str, firmware: object, sim: object) -> None:
        if firmware != sim:
            out.append(f"{what}: firmware {firmware!r}, simulator {sim!r}")

    settings = fw.settings()
    compare("names of the settings", [s.name for s in settings], [s.name for s in cfg.specs()])
    for a, b in zip(settings, _settings(cfg.specs()), strict=False):
        compare(f"setting {a.name}", a, b)
    names = re.findall(r'"(\w+)"', fw.body("watch_logic.c", "NAMES[]"))
    compare("watch settings", set(names), set(cfg.WATCH_NAMES))
    names = re.findall(r'"(\w+)"', fw.body("settings_logic.c", "RADAR_NAMES[]"))
    compare("radar detector settings", set(names), set(cfg.RADAR_NAMES))
    names = re.findall(r'"(\w+)"', fw.body("settings_logic.c", "CLUB_NAMES[]"))
    compare("club flash settings", set(names), set(cfg.CLUB_NAMES))
    table = re.findall(
        r"\{\s*([\d.]+)f, (\d+), (\d+), (\d+)\s*\}",
        fw.body("radar_speed.c", "radar_flash_table[RADAR_FLASH_ROWS] ="),
    )
    rows_c = tuple((float(v), int(n), int(ball), int(club)) for v, n, ball, club in table)
    compare("flash table", rows_c, records.FLASH_TABLE)
    impact = re.findall(
        r"p->(\w+) = ([\d.]+)f;", fw.body("radar_speed.c", "void radar_impact_defaults")
    )
    keys = ("a_ms", "b", "min_mps", "max_mps", "min_ms", "max_ms")
    compare(
        "impact time",
        {name: float(value) for name, value in impact},
        dict(zip(keys, records.IMPACT, strict=True)),
    )
    for name, value in CONSTANTS.items():
        compare(name, fw.define(name), value)
    for expression, value in EXPRESSIONS.items():
        compare(expression, fw.number(expression), value)
    for name, text in STRING_DEFINES.items():
        compare(name, fw.string_define(name), text)
    limits = re.findall(r"strlen\(text\) > (\d+)", fw.texts["settings_logic.c"])
    compare(
        "longest number texts",
        [int(x) for x in limits],
        [cfg.MAX_U32_TEXT, cfg.MAX_FLOAT_TEXT],
    )
    literals = fw.all_strings()
    out += [f"not a text of the firmware: {t!r}" for t in TEXT_LITERALS if t not in literals]
    dump = fw.printed_texts("dump.c", "static int cmd_dump")
    out += [f"not a text of 'dump': {t!r}, firmware {dump!r}" for t in DUMP_TEXTS if t not in dump]
    for (file, function), limits_of in NUMBER_RANGES.items():
        compare(f"number range of {function}", fw.number_ranges(file, function), [limits_of])
    refusal = controller.REASON_ARM_TIME.removeprefix("Refused: ")
    parse = fw.body("strobe_logic.c", "const char *strobe_ready_parse")
    if f'"{refusal}"' not in parse:  # not a text of 'arm'
        out.append(f"arm time refusal of 'ready': not {refusal!r}")
    out += _ready_wiring(fw, parse)
    out += _r14_state(fw)
    out += _r15_state(fw)
    out += _cal_wiring(fw)
    rows = [
        tuple(part.removesuffix("\n") for part in row)
        for row in fw.print_calls("main.c", "static int cmd_status")
    ]
    compare("lines of 'status'", rows, STATUS_ROWS)
    compare(
        "print_volts",
        _formats(fw, "main.c", "void print_volts"),
        sorted([console.VOLTS, console.VOLTS_NONE]),
    )
    compare(
        "lines of 'ball'",
        _formats(fw, "shot.c", "void shot_print_ball"),
        sorted(console.BALL_FORMATS.values()),
    )
    compare(
        "lines of 'shot'",
        _formats(fw, "shot.c", "static int cmd_shot"),
        sorted(console.SHOT_FORMATS.values()),
    )
    compare(
        "print_time",
        _formats(fw, "shot.c", "static void print_time"),
        sorted([console.TIME, console.TIME_NONE]),
    )
    shot = fw.body("shot.c", "static int cmd_shot")
    labels = re.findall(r'print_time\("([^"]*)"', shot)
    compare("labels of 'shot'", labels, list(console.TIME_LABELS.values()))
    gate = re.search(r'r\.gate_open \? "([^"]*)" : "([^"]*)"', shot)
    compare(
        "gate of 'shot'",
        gate and gate.groups(),
        (console.GATE_OPEN_TEXT, console.GATE_NONE_TEXT),
    )
    exposure = re.findall(r'"([^"]*)"', fw.body("shot.c", "static const char *exposure_text"))
    compare("exposure of 'shot'", exposure, [console.EXPOSURE_NOT_KNOWN, "yes", "no"])
    states = re.findall(r'"(\w+)"', fw.body("shot.c", "STATE_NAME[]"))
    compare("names of the sequencer states", states, STATES)
    strobe = _strobe_states(fw)
    compare("names of the strobe states", strobe, STROBE_STATES)
    compare(
        "names of the arm modes",
        fw.names_of_switch("strobe.c", "const char *strobe_mode_name"),
        MODES,
    )
    compare(
        "names of the triggers",
        fw.names_of_switch("link_fmt.c", "const char *shot_trigger_name"),
        {"TRIG_RADAR": "radar", "TRIG_MIC": "mic", "TRIG_MANUAL": "manual", "default": "none"},
    )
    sources = re.findall(r'(\w+) \? "(\w+)"', fw.body("link_fmt.c", "const char *link_src_name"))
    compare(
        "names of the ignored triggers",
        dict(sources),
        {"LINK_SRC_RADAR": "radar", "LINK_SRC_MIC": "mic", "LINK_SRC_MANUAL": "manual"},
    )
    # The state words with which the firmware update permits a write (update.py).
    compare(
        "strobe states of the firmware update",
        {strobe.get(state) for state in UPDATE_STATES},
        set(STROBE_FREE),
    )
    if "IDLE" not in states:
        out.append("the firmware update needs the sequencer state IDLE")
    return out


def _strobe_states(fw: FirmwareSource) -> dict[str, str]:
    """The state names that ``strobe_get_status`` gives, by the state of the module."""
    body = fw.body("strobe.c", "void strobe_get_status")
    found = re.findall(
        r'(?:case\s+(\w+)|(default)|if \(s_lock == (NULL)\) \{)\s*:?\s*st->state\s*=\s*"([^"]*)"',
        body,
    )
    assert len(found) == body.count("st->state ="), "a state name that the parser cannot read"
    return {a or b or c: name for a, b, c, name in found}


STATES = ["IDLE", "READY", "TRIGGERED", "WAIT_SHUTTER", "FLASH", "COLLECT", "SEND", "LOCKOUT"]


def test_the_simulator_agrees_with_the_firmware_source() -> None:
    assert differences(FirmwareSource(TEXTS)) == []


def _changed(file: str, old: str, new: str) -> FirmwareSource:
    """The firmware source with one change by hand (only in memory)."""
    assert TEXTS[file].count(old) == 1, (file, old, TEXTS[file].count(old))
    return FirmwareSource(TEXTS | {file: TEXTS[file].replace(old, new)})


@pytest.mark.parametrize(
    ("file", "old", "new", "found"),
    [
        ("link_fmt.h", "DUMP_IGNORED_MAX    24", "DUMP_IGNORED_MAX    25", "DUMP_IGNORED_MAX"),
        ("link_fmt.h", f"LINK_PROTO          {controller.PROTO}",
         f"LINK_PROTO          {controller.PROTO + 1}", "LINK_PROTO"),
        ("evring.h", "EVRING_N   64u", "EVRING_N   128u", "EVRING_N"),
        ("strobe_logic.h", "STROBE_WIDTH_MAX_US          40u", "STROBE_WIDTH_MAX_US          47u",
         "setting flash_width_us"),
        ("strobe_logic.h", "STROBE_GAP_MIN_US            400u", "STROBE_GAP_MIN_US            300u",
         "setting flash_period_us"),
        ("watch_logic.h", "WATCH_HZ_MAX            20u", "WATCH_HZ_MAX            30u",
         "setting watch_hz"),
        ("settings_logic.c", "U32(lockout_ms, 0, 5000,", "U32(lockout_ms, 0, 6000,",
         "setting lockout_ms"),
        ("settings_logic.c", ".radar_threshold = 6.0f", ".radar_threshold = 6.5f",
         "setting radar_threshold"),
        ("settings_logic.c", ".camera_sync = CAMERA_SYNC_STROBE,",
         ".camera_sync = CAMERA_SYNC_DELAY,", "setting camera_sync"),
        ("settings_logic.c", "U32(mic_enable,", "U32(mic_on,", None),
        ("settings_logic.c", ".radar_direction = -1,", ".radar_direction = 1,",
         "setting radar_direction"),
        ("settings_logic.c", "I32(radar_direction, -1, 1,", "I32(radar_direction, -2, 1,",
         "setting radar_direction"),
        ("settings_logic.c", '"radar_direction", "radar_track_hz",', '"radar_direction",',
         "radar detector settings"),
        ("settings_logic.c", ".club_flash_count = 4,", ".club_flash_count = 8,",
         "setting club_flash_count"),
        ("settings_logic.c", '"club_delay_us", "ball_predict_us",', '"club_delay_us",',
         "club flash settings"),
        ("club_logic.h", "CLUB_GAP_MARGIN_US   20", "CLUB_GAP_MARGIN_US   30",
         "STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US"),
        ("club_logic.h", "CLUB_AUTO_WAIT_MS    140", "CLUB_AUTO_WAIT_MS    150",
         "CLUB_AUTO_WAIT_MS"),
        ("radar_speed.h", "RADAR_CLUB_RATIO   1.53f", "RADAR_CLUB_RATIO   1.6f",
         "RADAR_CLUB_RATIO"),
        ("radar_speed.c", "{ 25.0f, 8, 3500, 3500 }", "{ 25.0f, 8, 3400, 3500 }", "flash table"),
        ("radar_speed.c", "p->b = 676.0f;", "p->b = 700.0f;", "impact time"),
        ("club_logic.h", "No microphone edge came", "No edge came", "CLUB_TEXT_NO_EDGE"),
        ("shot.c", '? "not known"', '? "none"', "exposure of 'shot'"),
        ("settings.h", "RADAR_BAND_MIN_HZ         200u", "RADAR_BAND_MIN_HZ         300u",
         "RADAR_BAND_MIN_HZ"),
        ("settings_logic.c", "strlen(text) > 12", "strlen(text) > 10", "longest number texts"),
        ("strobe.c", 'st->state = "armed"', 'st->state = "ARMED"', "names of the strobe states"),
        ("strobe.c", 'st->state = "not started"', 'st->state = "off"',
         "strobe states of the firmware update"),
        ("strobe.c", 'st->state = "fault"', 'st->state = "error"',
         "strobe states of the firmware update"),
        ("shot.c", '"IDLE", "READY"', '"REST", "READY"', "the firmware update needs"),
        ("strobe.c", 'return "normal"', 'return "standard"', "names of the arm modes"),
        ("link_fmt.c", 'return "manual"', 'return "hand"', "names of the triggers"),
        ("link_fmt.c", 'LINK_SRC_MANUAL ? "manual"', 'LINK_SRC_MANUAL ? "hand"',
         "names of the ignored triggers"),
        ("main.c", '%s\\n", st.state);', '%s\\n", strobe_mode_name(st.mode));',
         "lines of 'status'"),
        ("main.c", "    shot_print_ball();   /* 0.5.0", "    /* 0.5.0", "lines of 'status'"),
        ("main.c", "    shot_print_ball();   /* 0.5.0",
         '    printf("New\\n"); shot_print_ball();   /* 0.5.0', "lines of 'status'"),
        ("strobe_logic.c", "The arm time must be a whole number", "The time must be a whole number",
         "arm time refusal of 'ready'"),
        ("main.c", '"State          %s\\n"', '"State:         %s\\n"', "lines of 'status'"),
        ("shot.c", '"Sequencer state      %s\\n"', '"Sequencer            %s\\n"',
         "lines of 'shot'"),
        ("settings.h", "RADAR_PRE_MS_MAX          500u", "RADAR_PRE_MS_MAX          400u",
         "setting radar_pre_ms"),
        ("settings.h", "RADAR_POST_MS_MAX         1000u", "RADAR_POST_MS_MAX         900u",
         "setting radar_post_ms"),
        ("dump.h", "DUMP_SECONDS_MAX       10", "DUMP_SECONDS_MAX       9",
         "not a text of 'dump': 'Refused: The time"),
        ("dump.c", "The time must be a whole number of seconds", "The time must be a number",
         "not a text of 'dump': 'Refused: The time"),
        ("dump.c", "to %u.\\n\", (unsigned)DUMP_SECONDS_MAX);",
         "to %u.\\n\", (unsigned)DUMP_SHOTS_MAX);", "not a text of 'dump': 'Refused: The time"),
        ("dump.c", "to %u.\\n\", (unsigned)DUMP_SECONDS_MAX);",
         "to %u.\\n\", (unsigned)seconds);", "not a text of 'dump': 'Refused: The time"),
        ("dump.c", "A dump is in progress. Wait", "A dump runs. Wait",
         "not a text of 'dump': 'Refused: A dump"),
        ("dump.c", "argv[1], 1, DUMP_SECONDS_MAX,", "argv[1], 0, DUMP_SECONDS_MAX,",
         "number range of static int cmd_dump"),
        ("strobe_logic.c", "argv[next], STROBE_ARM_MIN_S, STROBE_ARM_MAX_S,",
         "argv[next], STROBE_ARM_MIN_S, STROBE_AUTO_LIMIT_MAX_S,",
         "number range of const char *strobe_ready_parse"),
        # Issue #50: 'ready extend' must not become a form that arms.
        ("strobe_logic.c", "*kind = STROBE_READY_EXTEND;", "*kind = STROBE_READY_NORMAL;",
         "kinds of 'ready' in the parser"),
        ("strobe_logic.c", "*kind = STROBE_READY_EXTEND;", "*kind = STROBE_READY_AUTO;",
         "kinds of 'ready' in the parser"),
        ("strobe_logic.c", 'argv[1], "extend")', 'argv[1], "extnd")',
         "kinds of 'ready' in the parser"),
        ("shot.c", "strobe_ready_parse(argc, argv, &kind, &seconds);", "NULL;",
         "'ready' does not use the parser"),
        ("shot.c", "strobe_ready_parse(argc, argv, &kind, &seconds);",
         "strobe_ready_parse(argc, argv, &kind, &seconds);\n"
         '    if (argc >= 2 && strcmp(argv[1], "extend") == 0) seconds = 30;',
         "'ready' reads its arguments itself"),
        ("shot.c", "strobe_ready_parse(argc, argv, &kind, &seconds);",
         "strobe_ready_parse(argc, argv, &kind, &seconds);\n    kind = STROBE_READY_NORMAL;",
         "'ready' changes the kind"),
        ("shot.c", "s_state == SQ_IDLE, s_ready_mode, kind, &why)",
         "false, s_ready_mode, kind, &why)", "'ready' does not use the decision"),
        ("shot.c", "bool user = (kind != STROBE_READY_AUTO);",
         "bool user = (kind == STROBE_READY_NORMAL);", "user extension of 'ready'"),
        # Issue #132: a halt in the last calibration frame, the camera triggers around a command.
        ("shot.c", "    if (why == NULL) {\n        why = cal_abort_why();\n    }\n", "",
         "calibration frames of shot.c: a halt in the last frame"),
        ("shot.c", "    s_w_last_cam_us = t_cam;\n", "",
         "calibration frames of shot.c: the time of the last watch frame"),
        # Issue #506, rule R15: the same.
        ("strobe.c", "    s_mode = STROBE_MODE_NONE;\n    s_recorded_mv = -1;\n",
         "    s_mode = STROBE_MODE_NONE;\n    s_recorded_mv = -1;\n    s_shot_n = 0;\n",
         "the state of rule R15 has one more use"),
        ("strobe.c", "why = strobe_check_shot_flash(count, period_us, esp_timer_get_time(), "
         "s_shot_start_us, s_shot_n);", "",
         "strobe_flash() does not decide, transmit and record with rule R15"),
        ("strobe.c", "s_shot_n = strobe_shot_record(s_shot_start_us, s_shot_n, count, period_us, "
         "s_tx_done_us - duration_us);", "",
         "strobe_flash() does not decide, transmit and record with rule R15"),
        ("strobe_logic.h", "STROBE_SHOT_WINDOW_MAX       32u", "STROBE_SHOT_WINDOW_MAX       48u",
         "STROBE_SHOT_WINDOW_MAX"),
        # Issue #132, rule R14: nothing gives a new budget, and each sequence uses it.
        ("strobe.c", "    s_mode = STROBE_MODE_NONE;\n    s_recorded_mv = -1;\n",
         "    s_mode = STROBE_MODE_NONE;\n    s_recorded_mv = -1;\n    s_cal_n = 0;\n",
         "the state of rule R14 has one more use in a different function"),
        ("strobe.c", "    s_mode = STROBE_MODE_NONE;\n    s_recorded_mv = -1;\n",
         "    s_mode = STROBE_MODE_NONE;\n    s_recorded_mv = -1;\n"
         "    memset(s_cal_start_us, 0, sizeof(s_cal_start_us));\n",
         "the state of rule R14 has one more use in a different function"),
        ("strobe.c", "        s_cal_start_us[s_cal_n++] = start_us;\n", "",
         "strobe_cal_flash() does not record the start"),
        ("strobe.c", "        s_cal_start_us[s_cal_n++] = start_us;\n",
         "        s_cal_start_us[s_cal_n++] = start_us;\n        s_cal_n = 0;\n",
         "the state of rule R14 has one more use in strobe_cal_flash()"),
        ("strobe.c", "s_any_pulse, s_last_end_us, s_cal_start_us, s_cal_n);",
         "s_any_pulse, s_last_end_us, NULL, 0);",
         "strobe_cal_flash() does not decide with the state"),
        ("main.c", f'FW_VERSION "{STRING_DEFINES["FW_VERSION"]}"', 'FW_VERSION "0.0.1"',
         "FW_VERSION"),
        # Issue #429: the lines of 'get' and 'set'.
        ("settings_logic.c", '"flashes per shot"', '"flashes for one shot"', "setting flash_count"),
        ("settings_logic.c", '"power / noise floor; v0: the block, ', '"power; v0: the block, ',
         "setting radar_threshold"),
    ],
)  # fmt: skip
def test_a_change_of_the_firmware_source_is_found(
    file: str, old: str, new: str, found: str | None
) -> None:
    changed = _changed(file, old, new)
    if found is None:  # a setting with a new name has no default: the parser stops
        with pytest.raises(KeyError):
            differences(changed)
        return
    texts = differences(changed)
    assert any(t.startswith(found) for t in texts), texts


def test_a_change_of_the_dump_limit_is_found_in_the_text_and_in_the_range() -> None:
    changed = _changed("dump.h", "DUMP_SECONDS_MAX       10", "DUMP_SECONDS_MAX       9")
    texts = differences(changed)
    assert [t.split(":")[0] for t in texts] == [
        "DUMP_SECONDS_MAX", "not a text of 'dump'", "number range of static int cmd_dump",
    ]  # fmt: skip
    assert "from 1 to 9." in texts[1]


def test_a_limit_from_a_file_that_is_not_read_is_a_clear_error() -> None:
    texts = {name: text for name, text in TEXTS.items() if name != "settings.h"}
    with pytest.raises(KeyError, match="no #define RADAR_PRE_MS_MAX in the files of FILES"):
        differences(FirmwareSource(texts))


def test_the_message_of_a_static_assert_is_not_a_text_of_the_console() -> None:
    old = "return \"The setting is not known. Type 'get' for the list.\";"
    changed = _changed("settings_logic.c", old, 'return "?";').texts["settings_logic.c"]
    changed += f'\n_Static_assert(A(1) == 1 && B == 2, "{cfg.NOT_KNOWN}");\n'
    texts = differences(FirmwareSource(TEXTS | {"settings_logic.c": changed}))
    assert texts == [f"not a text of the firmware: {cfg.NOT_KNOWN!r}"]


def test_two_status_lines_that_change_places_are_found() -> None:
    lines = TEXTS["main.c"].splitlines(keepends=True)
    k = next(k for k, line in enumerate(lines) if "Flashes sent   %u" in line)
    assert "Shot flashes   %u" in lines[k + 1]
    lines[k], lines[k + 1] = lines[k + 1], lines[k]
    texts = differences(FirmwareSource(TEXTS | {"main.c": "".join(lines)}))
    assert len(texts) == 1 and texts[0].startswith("lines of 'status'")


@pytest.mark.parametrize(
    "new",
    [
        "#if 0\n{line}\n#endif\n#define DUMP_IGNORED_MAX 29",
        "#if 0\n{line}\n#else\n# define DUMP_IGNORED_MAX 29\n#endif",
        "# define DUMP_IGNORED_MAX 29\n#if 0\n{line}\n#endif",
    ],
)
def test_a_name_with_two_values_is_an_error(new: str) -> None:
    """The parser does not read ``#if``: it does not select a value."""
    line = next(x for x in TEXTS["link_fmt.h"].splitlines() if "#define DUMP_IGNORED_MAX" in x)
    with pytest.raises(ValueError, match="DUMP_IGNORED_MAX has different values"):
        differences(_changed("link_fmt.h", line, new.format(line=line)))


def test_a_define_with_a_space_after_the_sign_is_read() -> None:
    changed = _changed(
        "link_fmt.h", "#define DUMP_IGNORED_MAX    24", "# define DUMP_IGNORED_MAX 23"
    )
    assert any(t.startswith("DUMP_IGNORED_MAX:") for t in differences(changed))


@pytest.mark.parametrize("name", CONSTANTS)
def test_a_change_of_each_constant_is_found(name: str) -> None:
    fw = FirmwareSource(TEXTS)
    fw.defines[name] = str(int(fw.define(name)) + 1)
    assert any(t.startswith(f"{name}:") for t in differences(fw))


def test_the_parser_of_the_firmware_source() -> None:
    fw = FirmwareSource(
        {
            "a.h": "#define A 10u /* a comment, 20 */\n#define B (A + 2u * 3)\n// #define C 1\n"
            '#define T "one" /* x */ " two"\n#define F 1.5f\n',
            "b.c": 'static int f(void)\n{\n    if (x) { cmd_printf("a } %u\\n"\n   "b\\n", 1); }\n'
            '    printf("no");\n}\nint g(void) { cmd_printf("c"); }\n',
        }
    )
    assert fw.define("A") == 10 and fw.define("B") == 16 and fw.define("F") == 1.5
    assert "C" not in fw.defines and fw.string_define("T") == "one two"
    assert fw.printed("b.c", "int f(") == ["a } %u\nb\n"]
    with pytest.raises(KeyError):
        fw.number("UNKNOWN + 1")
    fw = FirmwareSource(
        {
            "a.h": "#define MAX_N 5u\n",
            "b.c": 'int f(void) { cmd_printf("1 to %u, 5%%\\n", (unsigned)MAX_N);\n'
            ' cmd_printf("%d\\n", x);\n'
            ' if (!settings_parse_u32(argv[g(1, 2)], 1, MAX_N * 2, &v)) { cmd_printf("a"); } }\n'
            'int g(void) { cmd_printf("%u %u", MAX_N); }\n',
        }
    )
    assert fw.printed_texts("b.c", "int f(") == ["1 to 5, 5%\n", "%d\n", "a"]
    assert fw.number_ranges("b.c", "int f(") == [(1, 10)]
    with pytest.raises(ValueError, match="1 values for"):
        fw.printed_texts("b.c", "int g(")


# --- The behaviour of the simulator ---------------------------------------------------------


class Rig:
    """A simulated controller without a server and without its thread."""

    def __init__(self, **kwargs: Any) -> None:
        self.lines: list[str] = []
        out = SimOutput(SimFaults())
        self.ctl = SimController(out, seed=1, **kwargs)
        out.send = lambda line, kind="", *a, **k: self.lines.append(line)  # type: ignore[assignment,method-assign]

    def ask(self, command: str) -> tuple[bool, str]:
        result = self.ctl._do(command)
        return result.ok, result.text


INT = f"Refused: {cfg.NOT_WHOLE}"
DECIMAL = f"Refused: {cfg.NOT_DECIMAL}"


@pytest.mark.parametrize(
    ("setting", "text", "value"),
    [
        ("lockout_ms", "1000", 1000),
        ("lockout_ms", "000001000", 1000),  # 9 characters
        ("lockout_ms", "0000001000", INT),  # 10 characters
        ("lockout_ms", "0", 0),
        ("lockout_ms", "5000", 5000),
        ("lockout_ms", "5001", INT),
        ("lockout_ms", "1_000", INT),
        ("lockout_ms", "+100", INT),
        ("lockout_ms", "-1", INT),
        ("lockout_ms", "1e2", INT),
        ("lockout_ms", "100.0", INT),
        ("lockout_ms", "0x10", INT),
        # No case with a character that is not ASCII: the line reader of the firmware
        # (cmdreq.c ``edit``) removes these bytes before the number rule, so the answer is
        # "Refused: Use: set <name> <value>.". The simulator has no model of the line reader.
        ("radar_threshold", "7", 7.0),
        ("radar_threshold", "7.5", 7.5),
        ("radar_threshold", "7.", 7.0),
        ("radar_threshold", "1.50", 1.5),
        ("radar_threshold", "7.129", 7.13),  # the firmware sends two decimals
        ("radar_threshold", "1000.00001", 1000.0),  # a 32-bit float: 1000
        ("radar_threshold", "1000.1", DECIMAL),
        ("radar_threshold", "1.49", DECIMAL),
        ("radar_threshold", ".5", DECIMAL),  # read, but less than the minimum
        ("radar_threshold", "7.5000000000", 7.5),  # 12 characters
        ("radar_threshold", "7.50000000000", DECIMAL),  # 13 characters
        ("radar_threshold", "1e2", DECIMAL),
        ("radar_threshold", "+7", DECIMAL),
        ("radar_threshold", "7_0", DECIMAL),
        ("radar_threshold", "7.5.0", DECIMAL),
        ("radar_threshold", ".", DECIMAL),
        ("radar_threshold", "nan", DECIMAL),
        ("radar_threshold", "inf", DECIMAL),
        ("camera_sync", "delay", "delay"),
        ("camera_sync", "Delay", f"Refused: {cfg.NOT_SYNC}"),
        ("no_such", "1", f"Refused: {cfg.NOT_KNOWN}"),
        ("flash_period_us", "405", f"Refused: {cfg.BAD_GAP}"),
        ("flash_period_us", "80000", f"Refused: {cfg.BAD_LENGTH}"),
    ],
)
def test_the_number_rules_of_set(setting: str, text: str, value: object) -> None:
    rig = Rig()
    before = dict(rig.ctl.settings)
    ok, answer = rig.ask(f"set {setting} {text}")
    if isinstance(value, str) and value.startswith("Refused"):
        assert (ok, answer) == (False, value)
        assert rig.ctl.settings == before
    else:
        assert ok and rig.ctl.settings[setting] == value


@pytest.mark.parametrize("text", ["0", "601", "+30", "3_0", "30.0", "x", "0000000030"])
def test_the_number_rule_of_the_arm_time(text: str) -> None:
    rig = Rig()
    assert rig.ask(f"ready {text}") == (False, controller.REASON_ARM_TIME)
    assert not rig.ctl.armed


@pytest.mark.parametrize("text", ["0", "11", "+5", "1_0", "5.0", "x"])
def test_the_number_rule_of_dump(text: str) -> None:
    assert Rig().ask(f"dump {text}") == (False, controller.REASON_DUMP_TIME)


def _dump(rig: Rig) -> dict[str, Any]:
    """The ``dump`` and ``dump_gated`` records of a dump of 10 s."""
    lines: list[str] = []

    def send(line: str, kind: str, cancel: Callable[[], bool]) -> bool:
        lines.append(line)
        return True

    rig.ctl.output.send_dump = send  # type: ignore[method-assign]
    rig.ctl._dump_task(1, None, rig.ctl.clock.now_us(), 10, "idle", rig.ctl._boot_gen)
    head, gated = protocol.parse_line(lines[0]), protocol.parse_line(lines[-2])
    assert isinstance(head, protocol.Dump) and isinstance(gated, protocol.DumpGated)
    return {**head.raw, **gated.raw}


@pytest.mark.parametrize(("proto", "ignored"), [(4, 30), (3, 32)])
def test_the_lists_of_a_dump_keep_the_newest_events(proto: int, ignored: int) -> None:
    rig = Rig(proto=proto)
    time.sleep(0.05)
    start = rig.ctl.clock.now_us() - 40_000
    for k in range(100):  # more than the ring (64)
        rig.ctl._ignored.append({"us": start + k, "src": "mic"})
        rig.ctl._shot_times.append((k + 1, start + k))
        rig.ctl._mic_events.append(start + k)
        rig.ctl._gated.append((start + k, "radar"))
    raw = _dump(rig)
    assert [x["us"] for x in raw["ignored"]] == [start + k for k in range(100 - ignored, 100)]
    assert raw["shots"] == list(range(77, 101))
    assert raw["mic_us"] == [start + k for k in range(36, 100)]
    assert raw["gated"] == [[start + k, "radar"] for k in range(36, 100)]


def test_status_and_shot_of_an_idle_controller() -> None:
    rig = Rig()
    assert rig.ask("status")[1].splitlines() == [
        "State          disarmed",
        "Mode           none",
        "Seconds left   0",
        "Bank voltage   14.98 V",
        "Flashes sent   0",
        "Shot flashes   0 in the last 500 ms (32 at most)",
        "Last fault     none",
        "Ball gate            none (IDLE, bench arm or ball_gate 0)",
        "Watch frames         not running (settings: watch_hz 0, watch_flash_div 0, ball_gate 0)",
        "Watch counts         0 frames, 0 flashes, 0 no shutter, 0 late, 0 gated (from the last "
        "watch start)",
        "Gated triggers       0 since start-up",
    ]
    assert rig.ask("shot")[1].splitlines() == [
        "Sequencer state      IDLE",
        "Ignored triggers     0",
        "No shot since start-up.",
    ]
    assert rig.ask("status now") == (False, "Refused: The command 'status' has no arguments.")
    assert rig.ask("shot 1") == (False, "Refused: The command 'shot' has no arguments.")
    assert rig.ctl.shot_id == 0 and not rig.ctl.armed  # 'shot' starts nothing
    assert "Ball gate" not in Rig(proto=2).ask("status")[1]  # firmware 0.4.0


def test_status_of_an_arm() -> None:
    rig = Rig()
    assert rig.ask("ready 60")[0]
    lines = rig.ask("status")[1].splitlines()
    assert lines[:8] == [
        "State          armed",
        "Mode           normal",
        "Seconds left   60",
        "Last user key  0 s ago (ready auto needs less than auto_limit_s)",
        "Bank voltage   14.98 V",
        "Recorded        14.98 V",
        "Low limit      12.00 V",
        "Flashes sent   0",
    ]
    assert rig.ask("shot")[1].startswith("Sequencer state      READY\n")
    bench = Rig(bank_mv=1500)
    assert bench.ask("ready bench 60")[0]
    assert "Low limit      none (bench arm, empty bank)" in bench.ask("status")[1]
    bench = Rig(bank_mv=8000)
    assert bench.ask("ready bench 60")[0]
    assert "Low limit      6.80 V" in bench.ask("status")[1]


def test_shot_shows_the_last_shot_record() -> None:
    rig = Rig()
    assert rig.ask("set flash_count 2")[0] and rig.ask("ready 60")[0] and rig.ask("trig")[0]
    first = rig.ask("shot")[1].splitlines()
    assert first[0].split()[-1] in STATES[2:7] and first[2] == "No shot since start-up."
    deadline = time.monotonic() + 5
    while rig.ctl._last_shot is None and time.monotonic() < deadline:
        time.sleep(0.01)
        rig.ctl._tick()
    shot = rig.ctl._last_shot
    assert shot is not None
    cam, (f1, f2) = shot["camera_us"], shot["flash_us"]
    a, b, w = shot["shutter_a"], shot["shutter_b"], shot["radar"]

    def at(label: str, t: int) -> str:
        return f"{label:<22} {t} us ({t - cam:+d} us from the camera trigger)"

    assert rig.ask("shot")[1].splitlines() == [
        "Sequencer state      LOCKOUT",
        "Ignored triggers     0",
        "Shot                 1, trigger manual",
        at("Trigger event", shot["trigger_us"]),
        "Radar detection        none",
        "Microphone edge        none",
        at("Camera trigger", cam),
        "Camera A shutter      2 edge(s)",
        at("  open", a["open_us"]),
        at("  close", a["close_us"]),
        "Camera B shutter      2 edge(s)",
        at("  open", b["open_us"]),
        at("  close", b["close_us"]),
        "Flashes              2 x 12 us, period 1750 us, delay 200 us, camera_sync strobe",
        f"  flash  1            {f1} us ({f1 - cam:+d} us)",
        f"  flash  2            {f2} us ({f2 - cam:+d} us)",
        "Club flashes         0 of 4, period 5000 us, delay 30000 us",
        "Bank voltage before  14.98 V",
        "Flashes in exposure  yes",
        "Shutter time-out     no",
        "Microphone seen      no",
        "Aborted              no",
        "Ball gate            none (ball_gate 0 or bench arm)",
        f"Radar window         {w['n']} samples per channel from {w['first_us']} us, 0 missing",
    ]
    assert "Flashes sent   2" in rig.ask("status")[1]


def _status_row(row: tuple[str, ...], values: dict[str, object]) -> str:
    """The line that the firmware prints for a row of ``STATUS_ROWS``."""
    if row[0] == "print_volts":
        mv = values[row[2]]
        assert isinstance(mv, int)
        if mv < 0:
            return console.VOLTS_NONE % row[1]
        return console.VOLTS % (row[1], mv // 1000, mv % 1000 // 10)
    return row[1] % tuple(values[name] for name in row[2:])


def test_status_prints_the_values_in_the_sequence_of_the_firmware() -> None:
    seen: set[int] = set()
    for mode, recorded, low in (
        (None, -1, -1),
        ("normal", 14_510, 12_000),
        ("bench", 8000, 6800),
        ("bench", 1500, -1),
    ):
        state = STROBE_STATES["ST_DISARMED" if mode is None else "ST_ARMED"]
        values: dict[str, object] = {
            "st.state": state,
            "strobe_mode_name(st.mode)": mode or MODES["default"],
            "st.seconds_left": 41,
            "st.since_user_s": 17,
            "st.bank_mv": 14_980,
            "st.recorded_mv": recorded,
            "st.low_limit_mv": low,
            "st.flashes": 23,
            "st.shot_used": 9,
            "st.last_fault": "a fault text",
        }
        lines = console.status_lines(
            console.StrobeStatus(mode, 41, 17, 14_980, recorded, 23, "a fault text", 9)
        )
        rows = [_status_row(row, values) for row in STATUS_ROWS[:-1]]
        places = [rows.index(line) for line in lines]
        assert places == sorted(set(places))
        seen |= set(places)
        # The firmware update reads the state from this text.
        assert parse_state("\n".join(lines), None)[0] == state
    assert seen == set(range(len(STATUS_ROWS) - 2))  # not the latched fault, not 'ball'
    rig = Rig()
    assert rig.ask("status")[1].endswith("\n" + rig.ask("ball")[1])


def test_the_trigger_names_of_the_simulator() -> None:
    names = []
    for source in ("radar", "mic", "manual"):
        rig = Rig()
        rig.ctl.settings["mic_enable"] = 1
        rig.ctl.test_ready(60)
        assert rig.ask("trig")[0] if source == "manual" else rig.ctl.inject_shot(source)
        assert rig.ctl._shot is not None
        names.append(rig.ctl._shot.trigger)
    texts = FirmwareSource(TEXTS).names_of_switch("link_fmt.c", "const char *shot_trigger_name")
    assert [*names, "none"] == list(texts.values())


def test_the_states_with_a_shot_in_progress() -> None:
    """``shot_is_active`` (issue #625): the controller refuses ``set impact_offset_mm`` in each
    state from the trigger to the last record. The host tests of the firmware do not run shot.c,
    so this test reads its text."""
    text = FirmwareSource(TEXTS).texts["shot.c"]
    enum = re.search(r"typedef enum \{([^}]*)\} sq_t;", text)
    body = re.search(r"bool shot_is_active\(void\)\s*\{(.*?)\n\}", text, re.S)
    assert enum is not None and body is not None
    states = set(re.findall(r"SQ_\w+", enum[1]))
    rule = re.search(r"bool active = \((.*?)\);", body[1])
    assert rule is not None and "return active;" in body[1]
    quiet = [re.fullmatch(r"s_state != (SQ_\w+)", part) for part in rule[1].split(" && ")]
    active = states - {m[1] for m in quiet if m is not None}
    assert None not in quiet
    assert active == {f"SQ_{n}" for n in ("TRIGGERED", "WAIT_SHUTTER", "FLASH", "COLLECT", "SEND")}


def test_the_state_names_of_a_shot() -> None:
    run = records.ShotRun(
        1, "manual", 1_000_000, None, None, 0, cfg.default_settings(), 14_980, proto=4
    )
    head = records.shot_head(run, cameras=True)
    first, last = head["flash_us"][0], head["flash_us"][-1]
    times = [
        (head["camera_us"] - 1, "TRIGGERED"),
        (head["camera_us"], "WAIT_SHUTTER"),
        (first - 1, "FLASH"),
        (last, "FLASH"),
        (last + 100, "COLLECT"),
        (records.collect_end_us(head), "SEND"),
    ]
    assert [console.shot_state(head, None, t) for t, _ in times] == [name for _, name in times]
    halt = records.add_halt(None, "stop", head["camera_us"] + 10)
    assert console.shot_state(head, halt, head["camera_us"] + 20) == "SEND"


# ----- rule R15 (firmware 0.10.0, issue #506) ----------------------------------------------------


def test_rule_r15_in_the_simulator() -> None:
    """32 shot flashes are permitted in 500 ms, 33 are not; at 500 ms the first one is out."""
    first = [1_000_000 + k * 1000 for k in range(16)]
    second = [1_100_000 + k * 1000 for k in range(16)]
    assert records.shot_budget_refusal([], first) is None
    assert records.shot_budget_refusal(first, second) is None
    both = first + second
    assert records.shot_budget_refusal(both, [1_499_999]) == records.SHOT_BUDGET
    assert records.shot_budget_refusal(both, [1_500_000]) is None
    assert records.shot_budget_refusal(both, [1_500_000 + k * 1000 for k in range(16)]) is None
    assert records.shot_budget_refusal(both, [1_500_000 + k * 999 for k in range(16)])
    assert records.shot_budget_refusal(both, [0]) == records.SHOT_BUDGET  # a time that goes back


@pytest.mark.parametrize("proto", [6, 7, 8])
def test_a_shot_that_breaks_rule_r15_has_no_flash(proto: int) -> None:
    rig = Rig(proto=proto)
    now = rig.ctl.clock.now_us()
    rig.ctl._shot_starts.extend([now] * 32)
    assert rig.ask("ready 60")[0] and rig.ask("trig")[0]
    run = rig.ctl._shot
    assert run is not None
    head = records.shot_head(run, cameras=True)
    if proto == 6:  # firmware 0.8.0 does not have the rule
        assert len(head["flash_us"]) == 8 and head["flash_error"] is None
        assert "Shot flashes" not in rig.ask("status")[1]
    else:
        assert head["flash_us"] == [] and head["flash_error"] == records.SHOT_BUDGET
        assert "Shot flashes   32 in the last 500 ms (32 at most)" in rig.ask("status")[1]


def test_shots_without_a_lockout_never_break_rule_r15(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real shots, 16 flashes each, as fast as the simulator permits (``lockout_ms`` 0): no
    interval of 500 ms has more than 32 flashes, and some shots have no flash."""
    rig = Rig()
    ctl = rig.ctl
    now = ctl.clock.now_us()
    monkeypatch.setattr(ctl.clock, "now_us", lambda: now)
    for setting in ("lockout_ms 0", "radar_post_ms 50", "flash_count 16", "flash_period_us 1000"):
        ok, text = rig.ask(f"set {setting}")
        assert ok, text
    assert rig.ask("ready 60")[0]
    heads: list[dict[str, Any]] = []
    end = now + 10_000_000
    while now < end:
        if ctl.seq == "ready":
            assert rig.ask("trig")[0]
            assert ctl._shot is not None
            heads.append(records.shot_head(ctl._shot, cameras=True))
        now += 1000
        ctl._tick()
    flashes = [t for head in heads for t in head["flash_us"]]
    refused = [head for head in heads if not head["flash_us"]]
    assert flashes == sorted(flashes)
    assert len(heads) * 16 > 64 * 10  # without the rule, the flashes would pass the limit
    assert refused and {head["flash_error"] for head in refused} == {records.SHOT_BUDGET}
    windows = [sum(1 for t in flashes if first <= t < first + 500_000) for first in flashes]
    assert max(windows) == 32  # the limit is used, and never passed
