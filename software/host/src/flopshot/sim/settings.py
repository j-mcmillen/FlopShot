"""Settings of the simulated controller.

The names, defaults and ranges are from the firmware README (section "Settings") and
controller-link.md section 7.4 (``auto_limit_s``). The settings for more than one frame
(section 7.7, issue #42) are not simulated.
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
    SettingSpec("flash_count", 3, int, (1, 16)),
    SettingSpec("flash_width_us", 12, int, (1, 40)),
    SettingSpec("flash_period_us", 1500, int, (401, 100_000)),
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
SPEC_BY_NAME = {s.name: s for s in SPECS}


def default_settings() -> dict[str, Any]:
    return {s.name: s.default for s in SPECS}


def ranges() -> dict[str, list[Any]]:
    return {s.name: s.range_value() for s in SPECS}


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


def apply_setting(settings: dict[str, Any], name: str, text: str) -> int | float | str:
    """Change one setting in ``settings``. Raises ValueError with the reason in words."""
    spec = SPEC_BY_NAME.get(name)
    if spec is None:
        raise ValueError(f"unknown setting '{name}'")
    value = spec.parse(text)
    trial = dict(settings)
    trial[name] = value
    check_flash_pattern(trial["flash_count"], trial["flash_width_us"], trial["flash_period_us"])
    settings[name] = value
    return value
