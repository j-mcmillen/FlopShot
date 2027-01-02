"""Settings of the simulated controller.

The names, defaults, ranges, number rules and refusal texts are those of the firmware source
(``software/firmware/main/settings_logic.c``). ``tests/test_sim_firmware_agree.py`` compares
them with that source. The settings for more than one frame
(section 7.7, issue #42) are not simulated. Protocol 3 (firmware 0.5.0, issues #53 and #54)
adds the five watch and gate settings (``WATCH_SPECS``); the simulator of protocol 2 does
not have them. Protocol 4 (firmware 0.6.0, issue #162) adds ``mic_blank_after_us``
(``MIC_BLANK_SPECS``, controller-link.md section 9.1). Firmware 0.6.1 (protocol 4, section
9.5) adds ``mic_blank`` and changes three defaults: 8 flashes, 1750 us apart, and
``mic_blank_after_us`` 0. The simulators of protocol 3 and 2 keep the flash pattern of their
firmware (3 flashes, 1500 us apart: ``OLD_PATTERN``). Protocol 5 (firmware 0.7.0) has the
settings of protocol 4. Protocol 6 (firmware 0.8.0, issue #132, section 11) adds the three
settings of the calibration flashes (``CAL_SPECS``). Firmware 0.11.0 (protocol 7, issue #413,
section 12.4) adds the six settings of the radar club detector (``RADAR_SPECS``). Protocol 8
(firmware 0.12.0, issue #504, section 13.1) adds the four club flash settings (``CLUB_SPECS``).
Protocol 9 (firmware 0.13.0, issue #286, section 14.1) adds ``club_auto`` and
``impact_margin_us`` (``AUTO_SPECS``). Protocol 10 (firmware 0.14.0, issue #546,
radar-impact-prediction.md) adds the value 2 of ``club_auto``, and ``impact_offset_mm`` and
``mic_early_us`` (``CURVE_SPECS``). Protocol 11 (firmware 0.15.0, issue #625) has the same settings:
``impact_offset_mm`` also changes while the strobe is armed (``OFFSET_IN_SHOT``). Firmware 0.16.0
(issue #690, also protocol 11) permits a negative ``impact_offset_mm``.
"""

from __future__ import annotations

import struct
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

MAX_FLASHES = 16
MAX_SEQUENCE_US = 500_000
MIN_GAP_US = 400
#: The longest number texts that the firmware reads (settings_logic.c: 9 and 12 characters).
MAX_U32_TEXT = 9
MAX_FLOAT_TEXT = 12
_DIGITS = frozenset("0123456789")

#: The refusals of ``settings_apply`` and ``settings_check`` (settings_logic.c), of
#: ``strobe_check_sequence`` (strobe_logic.c) and of ``watch_check_rate`` (watch_logic.c). The
#: console writes "Refused: " before them.
NOT_KNOWN = "The setting is not known. Type 'get' for the list."
NOT_WHOLE = "The value must be a whole number in the range that 'get' shows."
NOT_DECIMAL = "The value must be a decimal number in the range that 'get' shows."
NOT_SYNC = "camera_sync must be strobe or delay."
BAD_COUNT = "The count must be from 1 to 16."
BAD_GAP = "The period must be at least the width plus 400 us."
#: Protocol 8 (club_logic.h): the gap of R3 and the margin after a club flash.
CLUB_GAP_US = 400 + 20  # STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US
BAD_CLUB_GAP = "club_flash_period_us must be flash_width_us plus 420 us or more."
#: club_logic.h ``CLUB_TEXT_SHORT_WAIT``.
CLUB_SHORT_WAIT = (
    "Warning: mic_wait_ms is shorter than the club flashes. With no microphone edge in this time, "
    "a shot has no ball flash."
)
#: club_logic.h ``CLUB_AUTO_WAIT_MS`` and ``CLUB_TEXT_AUTO_WAIT`` (protocol 9).
CLUB_AUTO_WAIT_MS = 140
CLUB_AUTO_WAIT = (
    "Warning: mic_wait_ms is less than 140 ms plus impact_margin_us. With club_auto 1, the impact "
    "of a slow swing or the predicted start can come later than mic_wait_ms, and the shot then has "
    "no ball flash."
)
#: club_logic.h ``CLUB_CURVE_PASS_MAX_MS``, ``CLUB_CURVE_CMPS_MIN`` (cm/s) and
#: ``CLUB_TEXT_CURVE_WAIT`` (protocol 10).
CLUB_CURVE_PASS_MAX_MS, CLUB_CURVE_CMPS_MIN = 160, 368
CLUB_CURVE_WAIT = (
    "Warning: mic_wait_ms is less than 160 ms plus impact_offset_mm / 3.68 plus impact_margin_us. "
    "With club_auto 2, the impact of a slow swing or the predicted start can come later than "
    "mic_wait_ms, and the shot then has no ball flash."
)
BAD_LENGTH = (
    "The sequence is longer than 500 ms: (count - 1) x period + width must be 500000 us or less."
)
BAD_WATCH_RATE = (
    "watch_flash_div x 1000000 / watch_hz must be 101000 us or more (rule R11: less than 10 watch "
    "flashes per second). Lower the rate first."
)


BAD_BAND = "radar_max_hz must be radar_min_hz plus 200 Hz or more."


def parse_u32(text: str, low: int, high: int) -> int | None:
    """A whole number as the firmware reads it (``settings_parse_u32``): the digits 0 to 9
    only, no sign, 9 characters or less, in the range. Else None."""
    if not 0 < len(text) <= MAX_U32_TEXT or not _DIGITS.issuperset(text):
        return None
    value = int(text)
    return value if low <= value <= high else None


def parse_i32(text: str, low: int, high: int) -> int | None:
    """As ``parse_u32``, with one optional ``-`` before the digits (``settings_parse_i32``)."""
    digits = parse_u32(text.removeprefix("-"), 0, 999_999_999)
    if digits is None:
        return None
    value = -digits if text.startswith("-") else digits
    return value if low <= value <= high else None


def parse_decimal(text: str, low: float, high: float) -> float | None:
    """A decimal number as the firmware reads it (``parse_float``): digits and one optional
    point, no sign, no exponent, 12 characters or less, in the range. Else None.

    The firmware keeps a 32-bit float and sends it with two decimals: this gives that value."""
    digits = text.replace(".", "", 1)
    if not digits or len(text) > MAX_FLOAT_TEXT or not _DIGITS.issuperset(digits):
        return None
    value = struct.unpack("f", struct.pack("f", float(text)))[0]
    if not low <= value <= high:
        return None
    return int(value * 100.0 + 0.5) / 100  # jsonw_fixed2


@dataclass(frozen=True, slots=True)
class SettingSpec:
    name: str
    default: int | float | str
    kind: type  # int, float or str
    limits: tuple[float, float] | None = None  # numbers
    choices: tuple[str, ...] | None = None  # text
    #: The unit and the help of the line that ``get`` and ``set`` show (``table_line``).
    unit: str = ""
    help: str = ""

    def range_value(self) -> list[Any]:
        if self.choices is not None:
            return list(self.choices)
        assert self.limits is not None
        lo, hi = self.limits
        if self.kind is int:
            return [int(lo), int(hi)]
        return [lo, hi]

    def parse(self, text: str) -> int | float | str:
        """The value of ``text``. Raises ValueError with the refusal of the firmware."""
        if self.choices is not None:
            if text not in self.choices:
                raise ValueError(NOT_SYNC)
            return text
        assert self.limits is not None
        lo, hi = self.limits
        if self.kind is int:
            whole = (parse_i32 if lo < 0 else parse_u32)(text, int(lo), int(hi))
            if whole is None:
                raise ValueError(NOT_WHOLE)
            return whole
        value = parse_decimal(text, lo, hi)
        if value is None:
            raise ValueError(NOT_DECIMAL)
        return value

    def table_line(self, value: int | float | str) -> str:
        """The line of the setting in the answers to ``get`` and ``set`` (``settings_line``)."""
        text = f"{value:.2f}" if self.kind is float else str(value)
        if self.choices is not None:
            limits = " or ".join(self.choices)
        else:
            assert self.limits is not None
            digits = 1 if self.kind is float else 0
            limits = " to ".join(f"{x:.{digits}f}" for x in self.limits)
        return f"{self.name:<20} {text:<8} {self.unit:<3} ({limits}) {self.help}"


SPECS: tuple[SettingSpec, ...] = (
    SettingSpec("flash_count", 8, int, (1, 16), help="flashes per shot"),
    SettingSpec("flash_width_us", 12, int, (1, 40), unit="us", help="flash width"),
    SettingSpec(
        "flash_period_us",
        1750,
        int,
        (401, 100_000),
        unit="us",
        help="start to start; at least width + 400 us; (count - 1) x period + width <= 500000 us",
    ),
    SettingSpec(
        "flash_delay_us",
        200,
        int,
        (0, 20_000),
        unit="us",
        help="both shutters open to the first flash (camera_sync strobe)",
    ),
    SettingSpec(
        "camera_sync",
        "strobe",
        str,
        choices=("strobe", "delay"),
        help="strobe: wait for the shutter signals; delay: wait camera_delay_us",
    ),
    SettingSpec(
        "camera_delay_us",
        2000,
        int,
        (0, 100_000),
        unit="us",
        help="camera trigger to the first flash (camera_sync delay)",
    ),
    SettingSpec(
        "shutter_timeout_us",
        20_000,
        int,
        (1000, 500_000),
        unit="us",
        help="longest wait for the two shutters",
    ),
    SettingSpec(
        "shutter_open_level",
        0,
        int,
        (0, 1),
        help="level of GPIO15/GPIO16 while the shutter is open (not measured)",
    ),
    SettingSpec(
        "trigger_high_us", 1000, int, (10, 100_000), unit="us", help="camera trigger high time"
    ),
    SettingSpec("radar_enable", 1, int, (0, 1), help="1: the radar detection starts a shot"),
    SettingSpec(
        "radar_threshold",
        6.0,
        float,
        (1.5, 1000.0),
        help="power / noise floor; v0: the block, v1: approaching side of the band (first value)",
    ),
    SettingSpec(
        "radar_blocks",
        3,
        int,
        (1, 40),
        help="consecutive 5 ms blocks above the threshold (first value)",
    ),
    SettingSpec("mic_enable", 1, int, (0, 1), help="1: the microphone starts a shot"),
    SettingSpec(
        "mic_wait_ms",
        50,
        int,
        (0, 1000),
        unit="ms",
        help="after a radar start: longest wait for the microphone",
    ),
    SettingSpec(
        "radar_pre_ms", 50, int, (0, 500), unit="ms", help="radar samples before the trigger"
    ),
    SettingSpec(
        "radar_post_ms", 100, int, (0, 1000), unit="ms", help="radar samples after the trigger"
    ),
    SettingSpec(
        "lockout_ms", 500, int, (0, 5000), unit="ms", help="after a shot, triggers are ignored"
    ),
    SettingSpec(
        "auto_limit_s",
        3600,
        int,
        (0, 3600),
        unit="s",
        help="ready auto: refused after this time from the last user key; 0: off",
    ),
)
#: Protocol 3: watch frames, watch flashes and the ball gate (contract section 2.1).
WATCH_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec("watch_hz", 0, int, (0, 20), unit="Hz", help="watch frames per second; 0: none"),
    SettingSpec(
        "watch_flash_div",
        0,
        int,
        (0, 20),
        help="a watch flash on every Nth watch frame; 0: none; "
        "watch_flash_div x 1000000 / watch_hz >= 101000 us",
    ),
    SettingSpec(
        "watch_flash_width_us", 12, int, (1, 40), unit="us", help="time of one watch flash"
    ),
    SettingSpec(
        "ball_gate",
        0,
        int,
        (0, 1),
        help="1: in a normal arm, a trigger starts a shot only while the ball gate is open",
    ),
    SettingSpec(
        "ball_hold_s", 120, int, (10, 600), unit="s", help="the ball gate closes after this time"
    ),
)
WATCH_NAMES = frozenset(s.name for s in WATCH_SPECS)
#: Protocol 4: the microphone blank near each flash (first values).
#: Firmware 0.6.1 adds ``mic_blank`` (0: the microphone is not blanked, the default) and
#: changes the default of ``mic_blank_after_us`` from 1500 to 0 (controller link 9.5).
MIC_BLANK_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec(
        "mic_blank_after_us",
        0,
        int,
        (0, 20_000),
        unit="us",
        help="microphone ignored after each flash (first value)",
    ),
    SettingSpec(
        "mic_blank",
        0,
        int,
        (0, 1),
        help="1: the microphone is ignored near each flash; 0: not ignored",
    ),
)
#: Protocol 6 (issue #132): the calibration flashes of one calibration frame. The limits are
#: those of ``flash_count``, ``flash_width_us`` and ``flash_period_us``.
CAL_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec("cal_flash_count", 8, int, (1, 16), help="flashes per calibration frame"),
    SettingSpec(
        "cal_flash_width_us", 40, int, (1, 40), unit="us", help="time of one calibration flash"
    ),
    SettingSpec(
        "cal_flash_period_us",
        1500,
        int,
        (401, 100_000),
        unit="us",
        help="start to start, calibration flashes; the rules of flash_period_us",
    ),
)
CAL_NAMES = tuple(s.name for s in CAL_SPECS)
#: Firmware 0.11.0 (protocol 7, issue #413): the club detector of the radar. The simulator only
#: keeps the values: its detector values and its shots do not depend on them.
RADAR_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec(
        "radar_detector",
        1,
        int,
        (0, 1),
        help="club detector: 0: v0 (block power), 1: v1 (speed band and direction)",
    ),
    SettingSpec(
        "radar_min_hz",
        1500,
        int,
        (200, 5000),
        unit="Hz",
        help="v1: low limit of the speed band; 161 Hz is 1 m/s (first value)",
    ),
    SettingSpec(
        "radar_max_hz",
        10_000,
        int,
        (1000, 23_800),
        unit="Hz",
        help="v1: high limit of the speed band; at least radar_min_hz + 200 Hz (first value)",
    ),
    SettingSpec(
        "radar_dir_ratio",
        2.0,
        float,
        (0.0, 100.0),
        help="v1: approaching power / receding power (first value)",
    ),
    SettingSpec(
        "radar_direction",
        -1,
        int,
        (-1, 1),
        help="v1: sign of the frequency of a club that comes nearer; 0: the two sides",
    ),
    SettingSpec(
        "radar_track_hz",
        0,
        int,
        (0, 10_000),
        unit="Hz",
        help="v1: largest step of the peak between two blocks; 0: off",
    ),
)
RADAR_NAMES = frozenset(s.name for s in RADAR_SPECS)
#: Protocol 8 (issue #504): the club flashes of a shot that the radar started. Their width is
#: ``flash_width_us``.
CLUB_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec(
        "club_flash_count",
        4,  # firmware 0.15.0 (issue #625); ``default_settings`` has the 0 of the versions before
        int,
        (0, 16),
        help="club flashes after a radar start, before the impact; 0: off",
    ),
    SettingSpec(
        "club_flash_period_us",
        5000,
        int,
        (421, 100_000),
        unit="us",
        help="start to start, club flashes; at least flash_width_us + 420 us",
    ),
    SettingSpec(
        "club_delay_us",
        30_000,
        int,
        (0, 200_000),
        unit="us",
        help="radar detection to the first club flash (first value)",
    ),
    SettingSpec(
        "ball_predict_us",
        62_000,
        int,
        (0, 500_000),
        unit="us",
        help="radar detection to the ball flashes if no microphone edge came; 0: off (first value)",
    ),
)
#: Protocol 9 (issue #286): the club speed gives the times of the flashes.
AUTO_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec(
        "club_auto",
        0,
        int,
        (0, 1),
        help="1: the club speed gives the times of the flashes after a radar start (detector v1)",
    ),
    SettingSpec(
        "impact_margin_us",
        0,
        int,
        (0, 50_000),
        unit="us",
        help="with club_auto 1: predicted impact to the ball flashes if no microphone edge came",
    ),
)
#: Protocol 10 (issue #546): the prediction of the impact from the radar curve (``club_auto`` 2).
CURVE_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec(
        "club_auto",
        0,
        int,
        (0, 2),
        help="1: the club speed gives the times of the flashes, 2: the radar curve (detector v1)",
    ),
    AUTO_SPECS[1],
    SettingSpec(
        "impact_offset_mm",
        50,
        int,
        (-300, 400),  # firmware 0.16.0 (issue #690); before: 0 to 400
        unit="mm",
        help="with club_auto 2: from the pass at the radar to the impact, in the radar speed "
        "scale; negative: impact first",
    ),
    SettingSpec(
        "mic_early_us",
        7000,
        int,
        (0, 50_000),
        unit="us",
        help="with club_auto 2: a microphone edge earlier than this before the predicted impact "
        "starts nothing",
    ),
)
CLUB_NAMES = frozenset(s.name for s in CLUB_SPECS + CURVE_SPECS)
#: The settings with the warning of ``club_wait_warning`` (settings.c ``cmd_set``). Before
#: protocol 9 only the first two.
CLUB_WARN_NAMES = (
    "club_flash_count",
    "mic_wait_ms",
    "club_auto",
    "impact_margin_us",
    "radar_detector",
    "impact_offset_mm",  # protocol 10
)
#: The smallest speed band (settings.h ``RADAR_BAND_MIN_HZ``).
MIN_BAND_HZ = 200
#: The latest protocol version (``controller.PROTO``).
LATEST = 11
#: Rule R11 with slack (contract section 7): watch_flash_div x period_us must be 101000 us or
#: more (period_us = 1000000 / watch_hz, an integer). Exactly 10 flashes each second is refused.
MIN_FLASH_SPACING_US = 101_000
WATCH_IDLE_ONLY = "Refused: change the watch settings while the strobe is disarmed."
RADAR_IDLE_ONLY = "Refused: change the radar detector settings while the strobe is disarmed."
CLUB_IDLE_ONLY = "Refused: change the club flash settings while the strobe is disarmed."
#: Protocol 11 (issue #625): ``impact_offset_mm`` changes in each state without a shot.
OFFSET_NAME = "impact_offset_mm"
OFFSET_IN_SHOT = "Refused: change impact_offset_mm while no shot is in progress."


#: Protocol 11 (firmware 0.15.0, issue #625): the defaults that changed. The names, the ranges and
#: the units are those of protocol 10.
DEFAULTS_11: dict[str, int] = {
    "mic_wait_ms": 200,
    "radar_min_hz": 1050,
    "club_auto": 2,
    "impact_margin_us": 5000,
}


def specs(proto: int = LATEST) -> tuple[SettingSpec, ...]:
    if proto >= 11:
        return tuple(replace(s, default=DEFAULTS_11.get(s.name, s.default)) for s in specs(10))
    if proto >= 10:
        return specs(8) + CURVE_SPECS
    if proto >= 9:
        return specs(8) + AUTO_SPECS
    if proto >= 8:
        return SPECS + WATCH_SPECS + MIC_BLANK_SPECS + CAL_SPECS + RADAR_SPECS + CLUB_SPECS
    if proto >= 7:
        return SPECS + WATCH_SPECS + MIC_BLANK_SPECS + CAL_SPECS + RADAR_SPECS
    if proto >= 6:
        return SPECS + WATCH_SPECS + MIC_BLANK_SPECS + CAL_SPECS
    if proto >= 4:
        return SPECS + WATCH_SPECS + MIC_BLANK_SPECS
    return SPECS + WATCH_SPECS if proto >= 3 else SPECS


SPEC_BY_NAME = {s.name: s for s in specs()}
_SPEC_BY_NAME_9 = {s.name: s for s in specs(9)}


#: The default flash pattern of firmware 0.5.0 and 0.4.0 (and 0.6.0): the simulators of
#: protocol 3 and 2 use it. The synthetic sessions (protocol 3) thus keep their records.
OLD_PATTERN: dict[str, int] = {"flash_count": 3, "flash_period_us": 1500}


def default_settings(proto: int = LATEST) -> dict[str, Any]:
    values = {s.name: s.default for s in specs(proto)}
    if proto < 4:
        values.update(OLD_PATTERN)
    if 8 <= proto < 11:
        values["club_flash_count"] = 0
    return values


def ranges(proto: int = LATEST) -> dict[str, list[Any]]:
    return {s.name: s.range_value() for s in specs(proto)}


def check_flash_pattern(count: int, width_us: int, period_us: int) -> None:
    """The strobe rules R2 to R4 for one sequence. Raises ValueError."""
    if count > MAX_FLASHES:
        raise ValueError(BAD_COUNT)
    if period_us < width_us + MIN_GAP_US:
        raise ValueError(BAD_GAP)
    if (count - 1) * period_us + width_us > MAX_SEQUENCE_US:
        raise ValueError(BAD_LENGTH)


def check_club_pattern(count: int, width_us: int, period_us: int) -> None:
    """The club flashes as one pattern (``settings_check``). ``count`` 0 (off): the period must
    still be correct. Raises ValueError."""
    if period_us < width_us + CLUB_GAP_US:
        raise ValueError(BAD_CLUB_GAP)
    check_flash_pattern(max(count, 1), width_us, period_us)


def club_predicts(settings: Mapping[str, Any]) -> bool:
    """A shot with club flashes and no microphone edge gets the predicted ball flashes
    (``club_predicts`` in club_logic.c)."""
    return 0 < settings.get("ball_predict_us", 0) <= settings["mic_wait_ms"] * 1000


def club_auto_applies(settings: Mapping[str, Any]) -> bool:
    """Protocol 9: the club speed gives the times (``club_auto_applies`` in club_logic.c)."""
    return bool(settings.get("club_auto", 0)) and settings.get("radar_detector") == 1


def club_curve_applies(settings: Mapping[str, Any]) -> bool:
    """Protocol 10: the radar curve gives the times (``club_auto`` 2)."""
    return club_auto_applies(settings) and settings["club_auto"] == 2


def club_applies(settings: Mapping[str, Any]) -> bool:
    """A shot that the radar started waits for the microphone edge before its ball flashes
    (``club_applies`` in club_logic.c)."""
    return int(settings.get("club_flash_count") or 0) > 0 or club_auto_applies(settings)


def club_wait_warning(settings: Mapping[str, Any]) -> str | None:
    """The warning of ``set`` for the settings ``CLUB_WARN_NAMES`` (``club_wait_warning`` in
    club_logic.c)."""
    if club_curve_applies(settings):
        way_us = -(-settings["impact_offset_mm"] * 100_000 // CLUB_CURVE_CMPS_MIN)
        limit_us = CLUB_CURVE_PASS_MAX_MS * 1000 + way_us + settings["impact_margin_us"]
        if settings["mic_wait_ms"] * 1000 < limit_us:
            return CLUB_CURVE_WAIT
    elif club_auto_applies(settings):
        limit_us = CLUB_AUTO_WAIT_MS * 1000 + settings["impact_margin_us"]
        if settings["mic_wait_ms"] * 1000 < limit_us:
            return CLUB_AUTO_WAIT
    count = settings.get("club_flash_count", 0)
    if not count or club_predicts(settings):
        return None
    pattern = (count - 1) * settings["club_flash_period_us"] + settings["flash_width_us"]
    short = settings["mic_wait_ms"] * 1000 < settings["club_delay_us"] + pattern
    return CLUB_SHORT_WAIT if short else None


def check_watch_rate(watch_hz: int, flash_div: int) -> None:
    """The watch flash rate rule (contract 2.1 and 7): less than 10 watch flashes each
    second, with slack."""
    if (
        watch_hz > 0
        and flash_div > 0
        and flash_div * (1_000_000 // watch_hz) < MIN_FLASH_SPACING_US
    ):
        raise ValueError(BAD_WATCH_RATE)


def check_radar_band(min_hz: int, max_hz: int) -> None:
    """The speed band of detector v1 has 200 Hz or more (``settings_check``)."""
    if max_hz < min_hz + MIN_BAND_HZ:
        raise ValueError(BAD_BAND)


def apply_setting(settings: dict[str, Any], name: str, text: str) -> int | float | str:
    """Change one setting in ``settings``. Raises ValueError with the refusal of the
    firmware (``settings_apply``).

    Only the names that ``settings`` has are known (protocol 2 has no watch settings,
    protocol 3 has no ``mic_blank_after_us``)."""
    known = SPEC_BY_NAME if "impact_offset_mm" in settings else _SPEC_BY_NAME_9
    spec = known.get(name)
    if spec is None or name not in settings:
        raise ValueError(NOT_KNOWN)
    value = spec.parse(text)
    trial = dict(settings)
    trial[name] = value
    if "watch_hz" in trial:
        check_watch_rate(int(trial["watch_hz"]), int(trial["watch_flash_div"]))
    if "radar_min_hz" in trial:
        check_radar_band(trial["radar_min_hz"], trial["radar_max_hz"])
    check_flash_pattern(trial["flash_count"], trial["flash_width_us"], trial["flash_period_us"])
    if "club_flash_count" in trial:
        count, period = trial["club_flash_count"], trial["club_flash_period_us"]
        check_club_pattern(count, trial["flash_width_us"], period)
    if "cal_flash_count" in trial:
        check_flash_pattern(*(trial[n] for n in CAL_NAMES))
    settings[name] = value
    return value
