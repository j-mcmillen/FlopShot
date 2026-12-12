"""Settings of the simulated controller.

The names, defaults and ranges are from the firmware README (section "Settings") and
controller-link.md section 7.4 (``auto_limit_s``). The settings for more than one frame
(section 7.7, issue #42) are not simulated. Protocol 3 (firmware 0.5.0, issues #53 and #54)
adds the five watch and gate settings (``WATCH_SPECS``); the simulator of protocol 2 does
not have them. Protocol 4 (firmware 0.6.0, issue #162) adds ``mic_blank_after_us``
(``MIC_BLANK_SPECS``, controller-link.md section 9.1). Firmware 0.6.1 (protocol 4, section
9.5) adds ``mic_blank`` and changes three defaults: 8 flashes, 1750 us apart, and
``mic_blank_after_us`` 0. The simulators of protocol 3 and 2 keep the flash pattern of their
firmware (3 flashes, 1500 us apart: ``OLD_PATTERN``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MAX_FLASHES = 16
MAX_SEQUENCE_US = 500_000
MIN_GAP_US = 400


@dataclass(frozen=True, slots=True)
class SettingSpec:
    name: str
    default: int | float | str
    kind: type  # int, float or str
    limits: tuple[float, float] | None = None  # numbers
    choices: tuple[str, ...] | None = None  # text

    def range_value(self) -> list[Any]:
        if self.choices is not None:
            return list(self.choices)
        assert self.limits is not None
        lo, hi = self.limits
        if self.kind is int:
            return [int(lo), int(hi)]
        return [lo, hi]

    def parse(self, text: str) -> int | float | str:
        """The value of ``text``. Raises ValueError with a reason in words."""
        if self.choices is not None:
            if text not in self.choices:
                raise ValueError(f"{self.name} must be one of {', '.join(self.choices)}")
            return text
        try:
            value: int | float = int(text) if self.kind is int else float(text)
        except ValueError:
            raise ValueError(f"{self.name} must be a number") from None
        assert self.limits is not None
        lo, hi = self.limits
        if not lo <= value <= hi:
            raise ValueError(f"{self.name} must be from {self.range_text()}")
        return value

    def range_text(self) -> str:
        if self.choices is not None:
            return " or ".join(self.choices)
        lo, hi = self.range_value()
        return f"{lo} to {hi}"


SPECS: tuple[SettingSpec, ...] = (
    SettingSpec("flash_count", 8, int, (1, 16)),
    SettingSpec("flash_width_us", 12, int, (1, 40)),
    SettingSpec("flash_period_us", 1750, int, (401, 100_000)),
    SettingSpec("flash_delay_us", 200, int, (0, 20_000)),
    SettingSpec("camera_sync", "strobe", str, choices=("strobe", "delay")),
    SettingSpec("camera_delay_us", 2000, int, (0, 100_000)),
    SettingSpec("shutter_timeout_us", 20_000, int, (1000, 500_000)),
    SettingSpec("shutter_open_level", 0, int, (0, 1)),
    SettingSpec("trigger_high_us", 1000, int, (10, 100_000)),
    SettingSpec("radar_enable", 1, int, (0, 1)),
    SettingSpec("radar_threshold", 6.0, float, (1.5, 1000.0)),
    SettingSpec("radar_blocks", 3, int, (1, 40)),
    SettingSpec("mic_enable", 1, int, (0, 1)),
    SettingSpec("mic_wait_ms", 50, int, (0, 1000)),
    SettingSpec("radar_pre_ms", 50, int, (0, 500)),
    SettingSpec("radar_post_ms", 100, int, (0, 1000)),
    SettingSpec("lockout_ms", 500, int, (0, 5000)),
    SettingSpec("auto_limit_s", 3600, int, (0, 3600)),
)
#: Protocol 3: watch frames, watch flashes and the ball gate (contract section 2.1).
WATCH_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec("watch_hz", 0, int, (0, 20)),
    SettingSpec("watch_flash_div", 0, int, (0, 20)),
    SettingSpec("watch_flash_width_us", 12, int, (1, 40)),
    SettingSpec("ball_gate", 0, int, (0, 1)),
    SettingSpec("ball_hold_s", 120, int, (10, 600)),
)
WATCH_NAMES = frozenset(s.name for s in WATCH_SPECS)
#: Protocol 4: the microphone blank near each flash (first values).
#: Firmware 0.6.1 adds ``mic_blank`` (0: the microphone is not blanked, the default) and
#: changes the default of ``mic_blank_after_us`` from 1500 to 0 (controller link 9.5).
MIC_BLANK_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec("mic_blank_after_us", 0, int, (0, 20_000)),
    SettingSpec("mic_blank", 0, int, (0, 1)),
)
#: Rule R11 with slack (contract section 7): watch_flash_div x period_us must be 101000 us or
#: more (period_us = 1000000 / watch_hz, an integer). Exactly 10 flashes each second is refused.
MIN_FLASH_SPACING_US = 101_000
WATCH_IDLE_ONLY = "Refused: change the watch settings while the strobe is disarmed."


def specs(proto: int = 4) -> tuple[SettingSpec, ...]:
    if proto >= 4:
        return SPECS + WATCH_SPECS + MIC_BLANK_SPECS
    return SPECS + WATCH_SPECS if proto >= 3 else SPECS


SPEC_BY_NAME = {s.name: s for s in specs(4)}


#: The default flash pattern of firmware 0.5.0 and 0.4.0 (and 0.6.0): the simulators of
#: protocol 3 and 2 use it. The synthetic sessions (protocol 3) thus keep their records.
OLD_PATTERN: dict[str, int] = {"flash_count": 3, "flash_period_us": 1500}


def default_settings(proto: int = 4) -> dict[str, Any]:
    values = {s.name: s.default for s in specs(proto)}
    if proto < 4:
        values.update(OLD_PATTERN)
    return values


def ranges(proto: int = 4) -> dict[str, list[Any]]:
    return {s.name: s.range_value() for s in specs(proto)}


def check_flash_pattern(count: int, width_us: int, period_us: int) -> None:
    """The strobe rules R2 to R4 for one sequence. Raises ValueError."""
    if count > MAX_FLASHES:
        raise ValueError(f"more than {MAX_FLASHES} flashes")
    if period_us < width_us + MIN_GAP_US:
        raise ValueError(f"flash_period_us must be flash_width_us + {MIN_GAP_US} us or more")
    if (count - 1) * period_us + width_us > MAX_SEQUENCE_US:
        raise ValueError(
            f"(flash_count - 1) x flash_period_us + flash_width_us must be {MAX_SEQUENCE_US} us "
            "or less"
        )


def check_watch_rate(watch_hz: int, flash_div: int) -> None:
    """The watch flash rate rule (contract 2.1 and 7): less than 10 watch flashes each
    second, with slack."""
    if (
        watch_hz > 0
        and flash_div > 0
        and flash_div * (1_000_000 // watch_hz) < MIN_FLASH_SPACING_US
    ):
        raise ValueError(
            f"watch_flash_div x period_us must be {MIN_FLASH_SPACING_US} us or more (lower the "
            "rate first)"
        )


def apply_setting(settings: dict[str, Any], name: str, text: str) -> int | float | str:
    """Change one setting in ``settings``. Raises ValueError with the reason in words.

    Only the names that ``settings`` has are known (protocol 2 has no watch settings,
    protocol 3 has no ``mic_blank_after_us``)."""
    spec = SPEC_BY_NAME.get(name)
    if spec is None or name not in settings:
        raise ValueError(f"unknown setting '{name}'")
    value = spec.parse(text)
    trial = dict(settings)
    trial[name] = value
    check_flash_pattern(trial["flash_count"], trial["flash_width_us"], trial["flash_period_us"])
    if "watch_hz" in trial:
        check_watch_rate(int(trial["watch_hz"]), int(trial["watch_flash_div"]))
    settings[name] = value
    return value
