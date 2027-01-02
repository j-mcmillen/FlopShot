"""The console texts of the commands ``status``, ``ball`` and ``shot`` of the simulator, the
request lines and the text of an ``ack`` record.

The formats are those of the firmware source (``software/firmware/main``: main.c
``cmd_status``, shot.c ``shot_print_ball`` and ``cmd_shot``, cmdline.c, cmdreq.c), without the
line end.
``tests/test_sim_firmware_agree.py`` compares them with that source. Pure functions: they
give text and send nothing.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from flopshot.sim.records import club_end_us, collect_end_us, halt_fate, has_club_phase

#: cmdline.c: the refusals of ``line_done`` and ``run`` (controller link 7.1).
LINE_TOO_LONG = "Refused: The line is longer than 127 characters."
BAD_REQUEST = "Refused: A request must be '@<number> <command>' with a number from 1 to 999999."
NO_COMMAND = "Refused: The request has no command."
UNKNOWN_COMMAND = "Refused: The command '%s' is not known. Type 'help'."
#: The options of ``help`` (ESP-IDF 5.5, components/console/commands.c): one time, 0 or 1.
_HELP_VERBOSE = re.compile(r"(?:^| )(?:-v ?|--verbose[ =])[01](?= |$)")
#: The console text of ``help`` with a wrong argument (a text of the simulator).
HELP_WRONG = "help: The arguments are not correct. Type 'help' for the commands."

#: cmdreq.h: the longest line, the longest word of the field ``cmd``, and the limits of the field
#: ``text`` of the ``ack`` record: its characters, and its characters after the JSON escapes.
MAX_LINE = 127
MAX_WORD = 32
MAX_ACK_TEXT = 1000
MAX_ACK_JSON = 3000

#: main.c ``print_volts`` (also the bank voltage of ``cmd_shot``).
VOLTS = "%s %d.%02d V"
VOLTS_NONE = "%s not available"

#: main.c ``cmd_status``. The labels of ``VOLTS`` are in ``STATUS_VOLT_LABELS``.
STATUS_FORMATS = {
    "state": "State          %s",
    "mode": "Mode           %s",
    "seconds": "Seconds left   %u",
    "user": "Last user key  %u s ago (ready auto needs less than auto_limit_s)",
    "no_low": "Low limit      none (bench arm, empty bank)",
    "flashes": "Flashes sent   %u",
    "shot_used": "Shot flashes   %u in the last 500 ms (32 at most)",  # firmware 0.10.0
    "fault": "Last fault     %s",
}
STATUS_VOLT_LABELS = {
    "bank": "Bank voltage  ",
    "recorded": "Recorded       ",
    "low": "Low limit     ",
}

#: shot.c ``shot_print_ball`` (firmware 0.5.0 and later).
BALL_FORMATS = {
    "open": "Ball gate            open, %u s of ball_hold_s remain",
    "closed": "Ball gate            closed (a trigger does not start a shot)",
    "none": "Ball gate            none (IDLE, bench arm or ball_gate 0)",
    "watch": "Watch frames         running: %u Hz, a watch flash on every %u. frame (0: none), "
    "%u us",
    "no_watch": "Watch frames         not running (settings: watch_hz %u, watch_flash_div %u, "
    "ball_gate %u)",
    "counts": "Watch counts         %u frames, %u flashes, %u no shutter, %u late, %u gated (from "
    "the last watch start)",
    "gated": "Gated triggers       %u since start-up",
}

#: shot.c ``cmd_shot``.
SHOT_FORMATS = {
    "state": "Sequencer state      %s",
    "ignored": "Ignored triggers     %u",
    "no_shot": "No shot since start-up.",
    "shot": "Shot                 %u, trigger %s",
    "shutter": "Camera %c shutter      %u edge(s)",
    "flashes": "Flashes              %u x %u us, period %u us, delay %u us, camera_sync %s",
    "one_flash": "  flash %2u            %d us (%+d us)",
    "no_flash": "No flash: %s",
    "ball_start": "Flashes started by   %s",
    "club": "Club flashes         %u of %u, period %u us, delay %u us",
    "one_club": "  club flash %2u       %d us (%+d us)",
    "club_error": "Club flash refused: %s",
    "club_speed": "Club speed (radar)   %.2f m/s",
    "club_fast": "Club speed           at the end of the table: the swing is possibly faster",
    "mic_early": "Early mic edges      %u ignored",
    "bank": "Bank voltage before  %d.%02d V",
    "no_bank": "Bank voltage before  not measured",
    "exposure": "Flashes in exposure  %s",
    "timeout": "Shutter time-out     %s",
    "mic": "Microphone seen      %s",
    "aborted": "Aborted              %s",
    "gate": "Ball gate            %s",
    "radar": "Radar window         %u samples per channel from %d us, %u missing",
    "no_radar": "Radar window         no data",
}
#: shot.c ``print_time``.
TIME = "%-22s %d us (%+d us from the camera trigger)"
TIME_NONE = "%-22s none"
TIME_LABELS = {
    "trigger_us": "Trigger event",
    "radar_us": "Radar detection",
    "mic_us": "Microphone edge",
    "camera_us": "Camera trigger",
    "open_us": "  open",
    "close_us": "  close",
    "impact_pred_us": "Predicted impact",
    "club_pass_us": "Club pass at radar",
}
#: shot.c ``exposure_text`` with ``camera_sync`` ``delay`` (firmware 0.12.0).
EXPOSURE_NOT_KNOWN = "not known"
GATE_OPEN_TEXT = "open"
GATE_NONE_TEXT = "none (ball_gate 0 or bench arm)"

#: strobe_logic.h: the bank voltage limits (mV) for the low-voltage check of an arm.
BANK_LOW_FAULT_MV = 12_000
BANK_EMPTY_MV = 2000
BENCH_DROP_MIN_MV = 1000
BENCH_DROP_PERCENT = 15


_REQUEST = re.compile(r"@([0-9]{1,6})(?: +(.*)|)", re.S)


#: The control characters that the line reader ignores (cmdreq.c ``edit``), for example a tab. Not
#: here: the line ends, and the keys of the line editor that the simulator does not have (Ctrl-C,
#: backspace, ESC and DEL).
_IGNORED = re.compile(r"[\x00-\x02\x04-\x07\t\x0b\x0c\x0e-\x1a\x1c-\x1f]")


def without_ignored(line: str) -> str:
    """The line as the line reader of the firmware keeps it: a tab is not a space."""
    return _IGNORED.sub("", line)


def read_line(line: str) -> tuple[int | None, str]:
    """The request number and the command of a line (cmdreq.c ``cmdreq_parse``). The number is
    None for a line of a person (no ``@``) and 0 for a request that is not correct. The command
    of a request can be empty."""
    if not line.startswith("@"):
        return None, line
    m = _REQUEST.fullmatch(line)
    return (int(m.group(1)), m.group(2) or "") if m else (0, "")


def help_ok(args: list[str], names: Collection[str]) -> bool:
    """The result of ``help``: at most one name, and it must be a command."""
    rest = _HELP_VERBOSE.sub("", " ".join(args), count=1).split()
    return not rest or (len(rest) == 1 and rest[0] in names)


def ack_text(answer: str) -> str:
    """The field ``text`` of the ``ack`` record (cmdreq.c ``cmdreq_text_append`` and
    ``cmdreq_text_finish``): no CR, no spaces and line feeds at the end, at most
    ``MAX_ACK_TEXT`` characters and ``MAX_ACK_JSON`` characters after the JSON escapes."""
    text = answer.replace("\r", "").replace("\t", " ")
    text = "".join(c if c == "\n" or " " <= c <= "~" else "?" for c in text).rstrip(" \n")
    used = mark = 0
    for k, c in enumerate(text):
        used += {'"': 2, "\\": 2, "\n": 6}.get(c, 1)
        if k >= MAX_ACK_TEXT or used > MAX_ACK_JSON:
            return text[:mark] + "..."
        if k + 4 <= MAX_ACK_TEXT and used + 3 <= MAX_ACK_JSON:
            mark = k + 1  # the longest part with room for "..."
    return text


def low_limit_mv(mode: str, recorded_mv: int) -> int:
    """strobe_logic.c ``strobe_low_limit_mv``: the low-voltage limit of an arm, or -1."""
    if mode == "normal":
        return BANK_LOW_FAULT_MV
    if recorded_mv < BANK_EMPTY_MV:
        return -1
    return recorded_mv - max(BENCH_DROP_MIN_MV, recorded_mv * BENCH_DROP_PERCENT // 100)


def volts(label: str, mv: int) -> str:
    if mv < 0:
        return VOLTS_NONE % label
    return VOLTS % (label, mv // 1000, mv % 1000 // 10)


@dataclass(frozen=True, slots=True)
class StrobeStatus:
    """The values of ``strobe_get_status`` (strobe.c)."""

    mode: str | None  # "normal", "bench" or None (not armed)
    seconds_left: int
    since_user_s: int
    bank_mv: int
    recorded_mv: int
    flashes: int
    last_fault: str
    shot_used: int | None = None  # None: a firmware before 0.10.0 (no rule R15)


def status_lines(st: StrobeStatus) -> list[str]:
    """``status`` without the lines of ``ball_lines``. The simulator has only the states
    armed and disarmed: it has no fault that stays latched."""
    f = STATUS_FORMATS
    armed = st.mode is not None
    lines = [
        f["state"] % ("armed" if armed else "disarmed"),
        f["mode"] % (st.mode or "none"),
        f["seconds"] % st.seconds_left,
    ]
    if armed:
        lines.append(f["user"] % st.since_user_s)
    lines.append(volts(STATUS_VOLT_LABELS["bank"], st.bank_mv))
    if st.mode is not None:
        lines.append(volts(STATUS_VOLT_LABELS["recorded"], st.recorded_mv))
        low = low_limit_mv(st.mode, st.recorded_mv)
        lines.append(volts(STATUS_VOLT_LABELS["low"], low) if low >= 0 else f["no_low"])
    lines.append(f["flashes"] % st.flashes)
    if st.shot_used is not None:
        lines.append(f["shot_used"] % st.shot_used)
    return [*lines, f["fault"] % st.last_fault]


def ball_lines(
    *,
    gate: str | None,
    hold_left_s: int,
    watch: Mapping[str, int] | None,
    settings: Mapping[str, Any],
    counts: Mapping[str, int],
    gated: int,
) -> list[str]:
    """``ball``, and the end of ``status``. ``watch``: ``flash_div`` and ``width_us`` of the
    watch frames that run, or None."""
    f = BALL_FORMATS
    lines = [f["open"] % hold_left_s if gate == "open" else f[gate or "none"]]
    if watch is not None:
        lines.append(f["watch"] % (settings["watch_hz"], watch["flash_div"], watch["width_us"]))
    else:
        names = ("watch_hz", "watch_flash_div", "ball_gate")
        lines.append(f["no_watch"] % tuple(settings[n] for n in names))
    names = ("frames", "flashes", "no_shutter", "late", "gated")
    lines.append(f["counts"] % tuple(counts[n] for n in names))
    return [*lines, f["gated"] % gated]


def shot_state(head: Mapping[str, Any], halt: Any, now_us: int) -> str:
    """The name of the sequencer state (shot.c ``STATE_NAME``) at ``now_us`` for the shot
    with the record ``head`` (without the halt)."""
    fate = halt_fate(head, halt)
    if now_us < int(head["camera_us"]):
        return "TRIGGERED"
    planned = head.get("flash_us") or []
    if head.get("camera_sync") == "strobe":
        opens = [(head.get(n) or {}).get("open_us") for n in ("shutter_a", "shutter_b")]
        if None in opens:
            timeout = int((head.get("settings") or {}).get("shutter_timeout_us", 0))
            opens = [int(head["camera_us"]) + timeout]
        if now_us < max(opens) and fate.cut_us is None:
            return "WAIT_SHUTTER"
    if planned and now_us < (fate.seq_end_us or planned[0]) and fate.cut_us is None:
        return "FLASH"
    if has_club_phase(head) and now_us < club_end_us(head) and fate.cut_us is None:
        return "FLASH"
    return "COLLECT" if now_us < (fate.cut_us or collect_end_us(head)) else "SEND"


def shot_lines(state: str, ignored: int, record: Mapping[str, Any] | None) -> list[str]:
    """``shot``: the sequencer state and the last ``shot`` record that was sent."""
    f = SHOT_FORMATS
    lines = [f["state"] % state, f["ignored"] % ignored]
    if record is None:
        return [*lines, f["no_shot"]]
    ref = record["camera_us"]

    def time(name: str, value: int | None) -> str:
        label = TIME_LABELS[name]
        return TIME_NONE % label if value is None else TIME % (label, value, value - ref)

    def yes(name: str) -> str:
        return "yes" if (record.get("flags") or {}).get(name) else "no"

    lines.append(f["shot"] % (record["id"], record["trigger"]))
    for name in ("trigger_us", "radar_us", "mic_us", "camera_us"):
        lines.append(time(name, record.get(name)))
    for letter in "ab":
        shutter = record.get(f"shutter_{letter}") or {}
        lines.append(f["shutter"] % (letter.upper(), shutter.get("edges") or 0))
        lines += [time(name, shutter.get(name)) for name in ("open_us", "close_us")]
    flash, times = record.get("flash") or {}, record.get("flash_us") or []
    values = tuple(flash.get(n) or 0 for n in ("width_us", "period_us", "delay_us"))
    lines.append(f["flashes"] % (len(times), *values, record.get("camera_sync")))
    for k, t in enumerate(times, 1):
        lines.append(f["one_flash"] % (k, t, t - ref))
    if record.get("flash_error") is not None:
        lines.append(f["no_flash"] % record["flash_error"])
    if record.get("ball_start") is not None:  # firmware 0.12.0: only with club flashes
        lines.append(f["ball_start"] % record["ball_start"])
    if "club_flash_us" in record:  # firmware 0.12.0 and later
        club, s = record["club_flash_us"], record["settings"]
        names = ("club_flash_count", "club_flash_period_us", "club_delay_us")
        lines.append(f["club"] % (len(club), *(s.get(n) or 0 for n in names)))
        for k, t in enumerate(club, 1):
            lines.append(f["one_club"] % (k, t, t - ref))
        if record.get("club_flash_error") is not None:
            lines.append(f["club_error"] % record["club_flash_error"])
    if record.get("club_speed_mps") is not None:  # firmware 0.13.0: with club_auto 1
        lines.append(f["club_speed"] % record["club_speed_mps"])
    if record.get("impact_pred_us") is not None:
        lines.append(time("impact_pred_us", record["impact_pred_us"]))
    if record.get("club_pass_us") is not None:  # firmware 0.14.0: with club_auto 2
        lines.append(time("club_pass_us", record["club_pass_us"]))
    if record.get("club_fast"):  # firmware 0.16.0
        lines.append(f["club_fast"])
    if record.get("mic_early_ignored"):
        lines.append(f["mic_early"] % record["mic_early_ignored"])
    mv = record.get("bank_mv")
    lines.append(f["no_bank"] if mv is None else f["bank"] % (mv // 1000, mv % 1000 // 10))
    known = (record.get("flags") or {}).get("flashes_in_exposure", False) is not None
    exposure = yes("flashes_in_exposure") if known else EXPOSURE_NOT_KNOWN
    lines.append(f["exposure"] % exposure)
    lines.append(f["timeout"] % yes("shutter_timeout"))
    lines.append(f["mic"] % yes("mic_seen"))
    lines.append(f["aborted"] % yes("aborted"))
    if "gate" in record:  # firmware 0.5.0 and later
        lines.append(f["gate"] % (GATE_OPEN_TEXT if record["gate"] == "open" else GATE_NONE_TEXT))
    radar = record.get("radar") or {}
    if yes("radar_ok") == "yes":
        lines.append(f["radar"] % (radar["n"], radar["first_us"], radar["missing"]))
    else:
        lines.append(f["no_radar"])
    return lines
