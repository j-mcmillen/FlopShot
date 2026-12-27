"""The rules for a group of controller settings (core/settings_rules.py, issue #427): the
ranges, the rules of more than one setting, and the order of the ``set`` commands."""

from __future__ import annotations

import random
from typing import Any

import pytest

from flopshot.core.core import setting_ranges
from flopshot.core.settings_rules import (
    CAL_RULE,
    CLUB_RULE,
    NO_RANGE_TEXT,
    NOT_KNOWN_TEXT,
    is_number,
    next_setting,
    plan_settings,
    same_value,
    value_problem,
)
from flopshot.sim import settings as cfg

RANGES = setting_ranges(cfg.ranges())


@pytest.mark.parametrize(
    ("value", "limits", "text"),
    [
        (16, {"min": 1, "max": 16}, ""),
        (17, {"min": 1, "max": 16}, "17 is out of the range 1 to 16"),
        (8.0, {"min": 1, "max": 16}, ""),
        (8.5, {"min": 1, "max": 16}, "8.5 is not a whole number"),
        (6.25, {"min": 1.5, "max": 1000.0}, ""),
        ("8", {"min": 1, "max": 16}, "'8' is not a number"),
        (True, {"min": 0, "max": 1}, "True is not a number"),
        ("delay", {"values": ["strobe", "delay"]}, ""),
        ("other", {"values": ["strobe", "delay"]}, "other is not one of: strobe, delay"),
        (1, None, NO_RANGE_TEXT),
        (1, {"min": 0}, NO_RANGE_TEXT),
    ],
)
def test_value_problem(value: object, limits: object, text: str) -> None:
    assert value_problem(value, limits) == text


def test_same_value_uses_the_decimals_of_the_firmware() -> None:
    assert same_value(6.123, 6.12) and same_value(6, 6.0)
    assert not same_value(6.13, 6.12) and not same_value(6, 7) and not same_value("6", 6)
    assert not is_number(10**400) and not is_number(float("nan")) and not is_number(True)


def test_a_plan_has_only_values_that_the_controller_can_take() -> None:
    present = cfg.default_settings()
    wanted: dict[str, Any] = {
        "flash_count": 4,
        "mic_wait_ms": -1,  # out of its range
        "flash_delay_us": 200,  # the present value
        "radar_threshold": 8.5,
        "later_setting": 1,
    }
    plan = plan_settings(present, RANGES, wanted)
    assert plan.send == {"flash_count": 4, "radar_threshold": 8.5}
    assert plan.problems == {
        "mic_wait_ms": value_problem(-1, RANGES["mic_wait_ms"]),
        "later_setting": NOT_KNOWN_TEXT,
    }


def test_values_that_the_firmware_refuses_together_are_not_sent() -> None:
    """Each value is in its range, but the sequence is longer than 500 ms: no value of the
    flash pattern goes (no half pattern), and the other values go."""
    plan = plan_settings(
        cfg.default_settings(),
        RANGES,
        {"flash_count": 16, "flash_period_us": 100_000, "lockout_ms": 700},
    )
    assert plan.send == {"lockout_ms": 700}
    assert set(plan.problems) == {"flash_count", "flash_period_us"}
    assert all(cfg.BAD_LENGTH in text for text in plan.problems.values())
    plan = plan_settings(cfg.default_settings(), RANGES, {"watch_hz": 20, "watch_flash_div": 1})
    assert plan.send == {}
    assert all(cfg.BAD_WATCH_RATE in text for text in plan.problems.values())


def test_a_value_out_of_its_range_stops_its_complete_group() -> None:
    """Review of pull request #467, finding 9: the count and the period went without the width."""
    plan = plan_settings(
        cfg.default_settings(),
        RANGES,
        {"flash_count": 4, "flash_period_us": 30_000, "flash_width_us": 41, "watch_hz": 5},
    )
    assert plan.send == {"watch_hz": 5}  # the other group goes
    reason = "41 is out of the range 1 to 40"
    together = f"goes only together with flash_width_us: {reason}"
    assert plan.problems == {
        "flash_width_us": reason,
        "flash_count": together,
        "flash_period_us": together,
    }
    plan = plan_settings(
        cfg.default_settings(), RANGES, {"watch_hz": 1000, "watch_flash_div": 3, "flash_count": 4}
    )
    assert plan.send == {"flash_count": 4}
    assert "watch_hz: 1000 is out of the range" in plan.problems["watch_flash_div"]


def test_the_speed_band_of_the_radar_detector() -> None:
    """Issue #413: a band of less than 200 Hz does not go. A new band above or below the present
    one goes in the order that the firmware accepts at each step."""
    present = cfg.default_settings()
    plan = plan_settings(present, RANGES, {"radar_min_hz": 1600, "radar_max_hz": 1799})
    assert plan.send == {} and all(cfg.BAD_BAND in text for text in plan.problems.values())
    assert set(plan.problems) == {"radar_min_hz", "radar_max_hz"}
    low = {"radar_min_hz": 200, "radar_max_hz": 1000}
    assert plan_settings(present, RANGES, low).send == low
    assert next_setting(present, {"radar_max_hz": 1000, "radar_min_hz": 200}) == "radar_min_hz"
    high = {"radar_min_hz": 5000, "radar_max_hz": 5200}
    assert next_setting({**present, **low}, high) == "radar_max_hz"
    assert plan_settings(present, RANGES, {"radar_direction": 1}).send == {"radar_direction": 1}


#: Count, width and period of the calibration flashes at each limit of the firmware
#: (``strobe_check_sequence`` in strobe_logic.c), and the refusal, or "" if they are permitted.
CAL_LIMITS: list[tuple[int, int, int, str]] = [
    (8, 40, 440, ""),
    (8, 40, 439, cfg.BAD_GAP),
    (8, 1, 401, ""),
    (8, 2, 401, cfg.BAD_GAP),
    (8, 40, 71_422, ""),  # 7 x 71422 + 40 = 499994
    (8, 40, 71_423, cfg.BAD_LENGTH),  # 500001
    (6, 40, 99_992, ""),  # 500000
    (6, 40, 99_993, cfg.BAD_LENGTH),
    (5, 40, 100_000, ""),
    (6, 1, 100_000, cfg.BAD_LENGTH),
    (16, 40, 33_330, ""),  # 499990
    (16, 40, 33_331, cfg.BAD_LENGTH),  # 500005
    (0, 40, 1500, "0 is out of the range 1 to 16"),
    (17, 40, 1500, "17 is out of the range 1 to 16"),
    (8, 0, 1500, "0 is out of the range 1 to 40"),
    (8, 41, 1500, "41 is out of the range 1 to 40"),
    (8, 1, 400, "400 is out of the range 401 to 100000"),
    (1, 40, 100_001, "100001 is out of the range 401 to 100000"),
]


@pytest.mark.parametrize(("count", "width", "period", "refusal"), CAL_LIMITS)
def test_each_limit_of_the_calibration_flashes(
    count: int, width: int, period: int, refusal: str
) -> None:
    """Issue #132: the values go only if the controller takes them together. If not, no changed
    value of the three goes, and the other values go."""
    wanted: dict[str, Any] = dict(zip(CAL_RULE, (count, width, period), strict=True))
    present = cfg.default_settings()
    changed = {n: v for n, v in wanted.items() if v != present[n]}
    plan = plan_settings(present, RANGES, {**wanted, "flash_count": 4})
    if refusal:
        assert plan.send == {"flash_count": 4}
        assert set(plan.problems) == set(changed)
        assert all(refusal in text for text in plan.problems.values())
    else:
        assert plan.send == {**changed, "flash_count": 4} and plan.problems == {}
    # The simulated controller gives the same answer, in the order of the app.
    left, refused = dict(changed), False
    while left:
        name = next_setting(present, left)
        try:
            cfg.apply_setting(present, name, str(left.pop(name)))
        except ValueError:
            refused = True
    assert refused == bool(refusal)


def test_the_order_has_no_step_that_the_firmware_refuses() -> None:
    """From each permitted state to each other one: ``apply_setting`` has the rules of the
    firmware, and it refuses no step."""
    rng = random.Random(427)

    def state() -> dict[str, Any]:
        while True:
            values = cfg.default_settings()
            # Frequently at a limit: there a wrong order fails.
            values["flash_count"] = rng.choice([1, 2, 6, 16, rng.randint(1, 16)])
            values["flash_width_us"] = rng.choice([1, 40, rng.randint(1, 40)])
            values["flash_period_us"] = rng.choice([401, 440, 33_333, 99_960, 100_000])
            values["cal_flash_count"] = rng.choice([1, 2, 6, 16, rng.randint(1, 16)])
            values["cal_flash_width_us"] = rng.choice([1, 40, rng.randint(1, 40)])
            values["cal_flash_period_us"] = rng.choice([401, 440, 33_333, 99_960, 100_000])
            values["club_flash_count"] = rng.choice([0, 1, 6, 16])
            values["club_flash_period_us"] = rng.choice([421, 460, 33_330, 99_960, 100_000])
            values["watch_hz"] = rng.choice([0, 9, 19, 20])
            values["watch_flash_div"] = rng.choice([0, 1, 2, 3])
            values["radar_min_hz"] = rng.choice([200, 800, 1500, 5000])
            values["radar_max_hz"] = rng.choice([1000, 1700, 5200, 23_800])
            try:
                cfg.check_flash_pattern(
                    values["flash_count"], values["flash_width_us"], values["flash_period_us"]
                )
                cfg.check_flash_pattern(*(values[n] for n in CAL_RULE))
                cfg.check_club_pattern(*(values[n] for n in CLUB_RULE))
                cfg.check_watch_rate(values["watch_hz"], values["watch_flash_div"])
                cfg.check_radar_band(values["radar_min_hz"], values["radar_max_hz"])
            except ValueError:
                continue
            return values

    wrong_order = 0
    for _ in range(500):
        present, wanted = state(), state()
        plan = plan_settings(present, RANGES, wanted)
        assert plan.problems == {}
        naive = dict(present)
        try:
            for name, value in plan.send.items():
                cfg.apply_setting(naive, name, str(value))
        except ValueError:
            wrong_order += 1
        left = dict(plan.send)
        while left:
            name = next_setting(present, left)
            cfg.apply_setting(present, name, str(left.pop(name)))
        assert present == wanted
    assert wrong_order > 20  # the order is necessary


def test_a_state_that_breaks_the_rules_does_not_stop_the_order() -> None:
    present = {**cfg.default_settings(), "flash_period_us": 100_000, "flash_count": 16}
    assert next_setting(present, {"flash_width_us": 20}) == "flash_width_us"
