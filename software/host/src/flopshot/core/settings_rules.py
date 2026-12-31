"""The rules for a group of controller settings that the app wants to change (issue #427).

Pure functions, Qt-free. The user interface uses them to show which values of a unit profile
the controller can take, and the core uses the same functions again with a new ``get`` just
before it sends the ``set`` commands (``ApplySettings``, core/core.py). Thus the window and
the core give the same answer.

A value must obey two types of rules:

- its own range, as ``get`` gives it (controller link 7.3);
- the rules that use more than one setting: the flash sequence (period, count and width), the
  sequence of the calibration flashes (the same rule, controller link 11.1), the club flashes
  with the width of the flashes of a shot (420 us between them, controller link 13.1), the rate
  of the watch flashes and the speed band of the radar detector (controller link 12.4).
  ``flopshot.sim.settings`` has these rules, and a test compares
  that module with the source of the firmware (tests/test_sim_firmware_agree.py). The firmware
  examines them at EACH ``set``. For this reason the order of the commands is important:
  ``next_setting`` selects an order in which each step obeys the rules.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from flopshot.sim.settings import (
    CLUB_WARN_NAMES,
    check_club_pattern,
    check_flash_pattern,
    check_radar_band,
    check_watch_rate,
    club_wait_warning,
)

SettingValue = int | float | str

#: The firmware sends a decimal value with two decimals (controller link 7.3).
DECIMAL_TOLERANCE = 0.005 + 1e-9
NOT_KNOWN_TEXT = "not known by this controller"
NO_RANGE_TEXT = "the controller gives no range for it"

FLASH_RULE = ("flash_count", "flash_width_us", "flash_period_us")
CAL_RULE = ("cal_flash_count", "cal_flash_width_us", "cal_flash_period_us")
CLUB_RULE = ("club_flash_count", "flash_width_us", "club_flash_period_us")
WATCH_RULE = ("watch_hz", "watch_flash_div")
BAND_RULE = ("radar_min_hz", "radar_max_hz")
#: Each rule with its check (``settings_check`` in settings_logic.c). The firmware uses the same
#: check for the flashes of a shot and for the calibration flashes.
RULES: tuple[tuple[tuple[str, ...], Callable[..., None]], ...] = (
    (FLASH_RULE, check_flash_pattern),
    (CAL_RULE, check_flash_pattern),
    (CLUB_RULE, check_club_pattern),
    (WATCH_RULE, check_watch_rate),
    (BAND_RULE, check_radar_band),
)


def is_number(value: object) -> bool:
    """A finite number that a float can hold (not a bool)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # a whole number that is too large
        return False


def same_value(a: object, b: object) -> bool:
    """The two values are the same setting (a decimal value: as the firmware sends it)."""
    if is_number(a) and is_number(b):
        assert isinstance(a, int | float) and isinstance(b, int | float)
        if isinstance(a, float) or isinstance(b, float):
            return abs(a - b) <= DECIMAL_TOLERANCE
        return a == b
    return type(a) is type(b) and a == b


def value_problem(value: object, limits: object) -> str:
    """Why the value is not in the range (``{"min", "max"}`` or ``{"values"}``, the form of
    ``ControllerSettings.ranges``). Empty: the value is permitted."""
    if not isinstance(limits, Mapping):
        return NO_RANGE_TEXT
    if "values" in limits:
        values = limits["values"]
        if any(type(v) is type(value) and v == value for v in values):
            return ""
        return f"{value} is not one of: {', '.join(str(v) for v in values)}"
    low, high = limits.get("min"), limits.get("max")
    if not is_number(low) or not is_number(high):
        return NO_RANGE_TEXT
    if not is_number(value):
        return f"{value!r} is not a number"
    assert isinstance(value, int | float)
    if isinstance(low, int) and isinstance(high, int) and value != int(value):
        return f"{value} is not a whole number"
    if not low <= value <= high:
        return f"{value} is out of the range {low} to {high}"
    return ""


def _broken_rules(values: Mapping[str, object]) -> dict[tuple[str, ...], str]:
    """The rules of more than one setting that ``values`` does not obey, with the text of the
    firmware. A rule with an unknown value is not examined (the controller decides)."""
    broken: dict[tuple[str, ...], str] = {}
    for names, check in RULES:
        numbers = [values.get(n) for n in names]
        if not all(is_number(n) for n in numbers):
            continue
        try:
            check(*(int(n) for n in numbers))  # type: ignore[call-overload]
        except ValueError as exc:
            broken[names] = str(exc)
    return broken


@dataclass(frozen=True, slots=True)
class SettingsPlan:
    """``send``: the values to send. ``problems``: the values that must not be sent, with the
    reason. A value that the controller has already is in neither."""

    send: dict[str, SettingValue] = field(default_factory=dict)
    problems: dict[str, str] = field(default_factory=dict)


def plan_settings(
    present: Mapping[str, object], ranges: Mapping[str, object], wanted: Mapping[str, SettingValue]
) -> SettingsPlan:
    """Which of the wanted values go to the controller."""
    plan = SettingsPlan()
    out_of_range: dict[str, str] = {}
    for name, value in wanted.items():
        if name not in present:
            plan.problems[name] = NOT_KNOWN_TEXT
        elif not same_value(value, present[name]):
            problem = value_problem(value, ranges.get(name))
            if problem:
                plan.problems[name] = problem
                out_of_range[name] = problem
            else:
                plan.send[name] = value
    # The controller must not keep one half of a flash pattern (or of a watch rate). If a value
    # of the group is not permitted by its range, no changed value of the group goes.
    for names, _check in RULES:
        reasons = [f"{n}: {out_of_range[n]}" for n in names if n in out_of_range]
        for name in names:
            if reasons and name in plan.send:
                del plan.send[name]
                plan.problems[name] = f"goes only together with {'; '.join(reasons)}"
    # The same if the values are in their ranges, but the firmware refuses them together.
    for names, reason in _broken_rules({**present, **plan.send}).items():
        for name in names:
            if name in plan.send:
                del plan.send[name]
                plan.problems[name] = f"refused together with the other values: {reason}"
    return plan


def next_setting(present: Mapping[str, object], left: Mapping[str, SettingValue]) -> str:
    """The setting of ``left`` (not empty) to send next: after its ``set``, the rules of more
    than one setting are obeyed.

    If ``present`` and the end state obey the rules, there is always such a setting: first the
    values that make a sequence shorter (or a rate lower), then the others. If there is none
    (the controller has a state that the rules do not permit), the first one goes and the
    controller decides."""
    for name, value in left.items():
        if not _broken_rules({**present, name: value}):
            return name
    return next(iter(left))


def controller_warning(text: str) -> str:
    """The warning in the answer to an accepted ``set`` (its last line), or an empty text."""
    at = text.find("Warning:")
    return "" if at < 0 else text[at:].strip()


def warning_after(warning: str, name: str, answer: str) -> str:
    """The warning after the accepted ``set`` of ``name``. The settings ``CLUB_WARN_NAMES`` tell
    in each answer if the values are good together. The other settings tell nothing."""
    return controller_warning(answer) if name in CLUB_WARN_NAMES else warning


def warning_still_true(warning: str, values: Mapping[str, Any]) -> str:
    """``warning``, or an empty text if ``values`` (all the values at the end) are good. A setting
    that gives no warning in its answer (for example ``club_flash_period_us``) can solve it."""
    try:
        return warning if club_wait_warning(values) is not None else ""
    except KeyError:  # not all the settings: the controller decides
        return warning


def as_setting(value: Any) -> SettingValue:
    """A whole number as an int, so that the text of ``set`` has no decimal point."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value
