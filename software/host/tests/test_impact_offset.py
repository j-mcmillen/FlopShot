"""The calculation of the learned distance from the radar to the impact (issue #546)."""

from __future__ import annotations

from typing import Any

import pytest

from flopshot.core.impact_offset import (
    MAX_SHOTS,
    MIC_LIMIT_US,
    MIN_MPS,
    MIN_SHOTS,
    START_WEIGHT_SHOTS,
    Distance,
    OffsetLearning,
    Rejected,
    ShotTimes,
    shot_distance,
    shot_times,
)


def record(**fields: Any) -> dict[str, Any]:
    return {
        "trigger": "radar",
        "flags": {"aborted": False},
        "club_speed_mps": 12.5,
        "club_pass_us": 1_000_000,
        "impact_pred_us": 1_004_000,
        "settings": {"impact_offset_mm": 50},
        "mic_us": 1_004_800,
        "mic_early_ignored": 0,
        "ball_start": "mic",
        **fields,
    }


def learned(start: int | None, *values: float) -> OffsetLearning:
    learning = OffsetLearning(start)
    for number, mm in enumerate(values, 1):
        learning.set(number, Distance(mm, "mic"))
    return learning


def test_the_launch_time_is_the_first_reference_and_the_microphone_the_second() -> None:
    times = shot_times(record())
    assert times == ShotTimes(1_000_000, 12.5, 1_004_800, 1_004_000)
    assert shot_distance(times, 1_004_000.0) == Distance(50.0, "launch")
    assert shot_distance(times, None) == Distance(60.0, "mic")


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"trigger": "mic"}, "the radar did not start the shot"),
        ({"flags": {"aborted": True}}, "the shot was stopped"),
        ({"club_pass_us": None}, "no pass time"),
        ({"club_speed_mps": None}, "no club speed"),
        ({"club_speed_mps": 2.0}, "2.0 m/s is not plausible"),
        ({"club_speed_mps": 80.0}, "80.0 m/s is not plausible"),
        ({"club_speed_mps": float("nan")}, "no club speed"),
        ({"club_speed_mps": 31.28, "club_fast": True}, "faster than the table"),
    ],
)
def test_a_record_that_is_not_usable_has_a_reason(fields: dict[str, Any], reason: str) -> None:
    found = shot_times(record(**fields))
    assert isinstance(found, Rejected) and reason in found.reason
    assert isinstance(shot_times(None), Rejected)


def test_each_speed_of_the_curve_fit_is_usable() -> None:
    """The lowest speed is 0.92 x the lowest reference speed of 4 m/s (issue #625)."""
    assert MIN_MPS == 3.68
    times = shot_times(record(club_speed_mps=3.68))
    assert isinstance(times, ShotTimes) and shot_distance(times, 1_013_587.0) == Distance(
        pytest.approx(50.0, abs=0.01), "launch"
    )
    assert isinstance(shot_times(record(club_speed_mps=3.67)), Rejected)


def test_the_prediction_is_the_one_that_the_ball_flashes_used() -> None:
    """The three values of the record are of one estimate (controller link, section 15.3)."""
    times = shot_times(record(impact_pred_us=1_008_000, settings={"impact_offset_mm": 100}))
    assert isinstance(times, ShotTimes) and times.predicted_us == 1_008_000


@pytest.mark.parametrize("ball_start", ["predicted", None])
def test_an_edge_that_the_controller_refused_is_not_a_reference(ball_start: str | None) -> None:
    refused = record(mic_us=1_000_000, mic_early_ignored=1, ball_start=ball_start)
    times = shot_times(refused)
    assert isinstance(times, ShotTimes) and times.mic_us is None
    found = shot_distance(times, None)
    assert isinstance(found, Rejected) and "came too early" in found.reason and not found.far
    assert shot_distance(times, 1_004_000.0) == Distance(50.0, "launch")


def test_an_edge_after_an_early_one_is_a_reference_if_it_started_the_flashes() -> None:
    times = shot_times(record(mic_early_ignored=2))
    assert isinstance(times, ShotTimes) and shot_distance(times, None) == Distance(60.0, "mic")
    # No early edge: an edge after the predicted start is a reference.
    times = shot_times(record(ball_start="predicted"))
    assert isinstance(times, ShotTimes) and shot_distance(times, None) == Distance(60.0, "mic")


@pytest.mark.parametrize("sign", [-1, 1])
def test_a_microphone_edge_far_from_the_prediction_is_not_a_reference(sign: int) -> None:
    near = ShotTimes(1_000_000, 10.0, 1_020_000 + sign * MIC_LIMIT_US, 1_020_000)
    assert isinstance(shot_distance(near, None), Distance)
    far = ShotTimes(1_000_000, 10.0, 1_020_000 + sign * (MIC_LIMIT_US + 1), 1_020_000)
    found = shot_distance(far, None)
    assert isinstance(found, Rejected) and "from the prediction" in found.reason and found.far
    assert isinstance(shot_distance(far, 1_020_000), Distance)  # the launch time has no limit


def test_a_shot_without_a_reference_or_with_an_impossible_distance_is_rejected() -> None:
    assert isinstance(shot_distance(ShotTimes(0, 10.0, None, 5000), None), Rejected)
    assert isinstance(shot_distance(ShotTimes(0, 10.0, 5000, None), None), Rejected)
    # Firmware 0.16.0: the impact is possibly before the pass (issue #690).
    assert shot_distance(ShotTimes(0, 10.0), -11_000) == Distance(-110.0, "launch")
    for launch_us in (-36_000, 41_000):  # -360 mm and 410 mm
        found = shot_distance(ShotTimes(0, 10.0), launch_us)
        assert isinstance(found, Rejected) and "mm is not plausible" in found.reason


def test_the_value_goes_from_the_start_value_to_the_median_step_by_step() -> None:
    assert learned(50, *[90] * (MIN_SHOTS - 1)).learned_mm is None
    values = [learned(50, *[90] * n).learned_mm for n in range(MIN_SHOTS, 200)]
    assert values[0] == round((START_WEIGHT_SHOTS * 50 + 3 * 90) / (START_WEIGHT_SHOTS + 3)) == 65
    assert values == sorted(values)  # type: ignore[type-var]
    assert values[-1] == 89  # the number of all shots counts, not only of the last 15
    assert learned(None, 90, 90, 90).learned_mm == 90  # no start value: the median


def test_one_bad_shot_has_a_small_effect_and_only_the_last_shots_count() -> None:
    assert learned(50, 50, 50, 50, 50, 390).learned_mm == 50
    learning = learned(50, *[90] * 5, *[50] * MAX_SHOTS)
    assert (learning.shots, learning.median_mm, learning.learned_mm) == (MAX_SHOTS + 5, 50, 50)


def test_a_record_counts_one_time() -> None:
    learning = learned(50, 50, 50, 50)
    learning.set(3, Distance(80, "launch"))
    learning.set(3, Distance(80, "launch"))
    assert learning.shots == 3 and learning.median_mm == 50
    learning.remove(3)
    learning.remove(3)
    assert learning.shots == 2 and learning.learned_mm is None
    # The analysis of an old record is repeated: its distance is not one of the last ones.
    learning = learned(50, *[50] * (MAX_SHOTS + 2))
    learning.set(1, Distance(400, "launch"))
    assert (learning.shots, learning.median_mm) == (MAX_SHOTS + 2, 50)
    # Also after a removal: there is space for one more, but record 1 was counted before.
    learning.remove(MAX_SHOTS + 2)
    learning.set(1, Distance(400, "launch"))
    assert (learning.shots, learning.median_mm) == (MAX_SHOTS + 1, 50)


def test_the_value_is_in_the_range_and_a_small_change_is_not_sent() -> None:
    assert learned(None, -40, -40, -40).learned_mm == -40  # firmware 0.16.0 (issue #690)
    assert learned(None, -340, -340, -340).learned_mm == -300
    learning = learned(50, 50, 50, 50)
    assert [learning.to_send(x) for x in (45, 46, 50, 54, 55)] == [50, None, None, None, 50]
    assert learning.to_send(None) is None and OffsetLearning().to_send(50) is None
    learning.restart(120)
    assert (learning.shots, learning.wanted_mm, learning.to_send(50)) == (0, 120, 120)
