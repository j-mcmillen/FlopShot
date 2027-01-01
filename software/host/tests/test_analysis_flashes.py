"""The flashes of a record, the impact time of the microphone, the club images of the flashes
(``flopshot.analysis.flashes``, vision-design.md section 6.3), and the checks of the fit with the
microphone and the radar (``flopshot.analysis.checks``, section 8.4)."""

from __future__ import annotations

import logging
import math
from dataclasses import replace

import pytest
from perfect_shot import LAUNCH_US, perfect_shot

from flopshot.analysis.calibration import MovementStatus
from flopshot.analysis.checks import with_checks
from flopshot.analysis.flashes import club_images, impact_from_microphone, record_flashes
from flopshot.analysis.settings import SETTINGS_VERSION, AnalysisSettings
from flopshot.analysis.types import AnalysisInput, ClubObservation, Flash, RadarValues
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.model import (
    AppInfo,
    CameraRecord,
    ControllerInfo,
    FrameRecord,
    Labels,
    ShotRecord,
)

S = AnalysisSettings()


def record(flash_a, flash_b, controller=None, settings=None) -> ShotRecord:
    def cam(flash_us):
        if flash_us is None:
            return CameraRecord("missing", None, [FrameRecord(0, "missing")])
        return CameraRecord("ok", None, [FrameRecord(0, "ok", flash_us=list(flash_us))])

    return ShotRecord(
        number=7,
        session_id="s",
        created_utc="2026-12-10T10:00:00Z",
        app=AppInfo(""),
        controller=ControllerInfo(None, None, None, None),
        trigger="radar",
        clock=None,
        controller_record=controller,
        controller_settings=settings,
        cameras={"a": cam(flash_a), "b": cam(flash_b)},
    )


def test_the_flashes_come_from_the_frame_of_camera_a_with_the_width_of_the_record():
    rec = record([100, 1600, 3100], [100, 1600, 3100], {FLASH_KEY: {"width_us": 10}})
    flashes = record_flashes(rec)
    assert [(f.frame, f.flash, f.start_us, f.t_us, f.width_us) for f in flashes] == [
        (0, 0, 100, 105.0, 10),
        (0, 1, 1600, 1605.0, 10),
        (0, 2, 3100, 3105.0, 10),
    ]


def test_the_flashes_come_from_camera_b_if_the_frame_of_camera_a_is_missing(caplog):
    rec = record(None, [100, 2100], settings={"flash_width_us": 14})
    flashes = record_flashes(rec)
    assert [(f.start_us, f.t_us, f.width_us) for f in flashes] == [
        (100, 107.0, 14),
        (2100, 2107.0, 14),
    ]


def test_different_flash_lists_use_the_controller_list_with_a_warning(caplog):
    controller = {"frame_flash_us": [[100, 1600, 3100]]}
    rec = record([100, 1600, 3100], [100, 1600], controller)
    with caplog.at_level(logging.WARNING, logger="flopshot.analysis.flashes"):
        flashes = record_flashes(rec)
    assert [f.start_us for f in flashes] == [100, 1600, 3100]
    assert any("differ" in r.getMessage() for r in caplog.records)
    # No width in the record: the firmware default, with a warning.
    assert flashes[0].width_us == 12
    assert any("width" in r.getMessage() for r in caplog.records)


def test_the_intervals_of_the_flashes_can_be_different():
    rec = record([0, 1000, 3000, 6000], [0, 1000, 3000, 6000], {FLASH_KEY: {"width_us": 12}})
    assert [f.t_us for f in record_flashes(rec)] == [6.0, 1006.0, 3006.0, 6006.0]


def test_the_impact_time_is_the_microphone_time_minus_the_sound_delay():
    rec = record([0], [0], {"mic_us": 5000})
    assert impact_from_microphone(rec, 2900.0) == pytest.approx(2100.0)
    assert impact_from_microphone(rec, None) is None
    assert impact_from_microphone(record([0], [0], {}), 2900.0) is None
    # F8 of the review: a negative or not finite sound delay is not a delay.
    assert impact_from_microphone(rec, -10.0) is None
    assert impact_from_microphone(rec, math.nan) is None
    assert impact_from_microphone(record([0], [0], {"mic_us": "5000"}), 2900.0) is None


def test_an_empty_list_of_camera_a_does_not_win_over_the_list_of_camera_b(caplog):
    # F8 of the review: an empty list of camera A gave a frame without flashes.
    rec = record([], [100, 2100, 4100], {FLASH_KEY: {"width_us": 12}})
    with caplog.at_level(logging.WARNING, logger="flopshot.analysis.flashes"):
        flashes = record_flashes(rec)
    assert [f.start_us for f in flashes] == [100, 2100, 4100]
    messages = [r.getMessage() for r in caplog.records]
    assert any("one list is empty" in m and "camera B is used" in m for m in messages)


def test_different_lists_without_a_controller_list_give_no_flashes_with_a_warning(caplog):
    # F8 of the review: the old warning said that the controller list was used, also when the
    # record had no controller list.
    rec = record([100, 1600], [100, 1700], {FLASH_KEY: {"width_us": 12}})
    with caplog.at_level(logging.WARNING, logger="flopshot.analysis.flashes"):
        flashes = record_flashes(rec)
    assert flashes == ()
    messages = [r.getMessage() for r in caplog.records]
    assert any("no controller list" in m for m in messages)
    assert not any("controller record is used" in m for m in messages)


@pytest.mark.parametrize(
    "controller",
    [
        {"frame_flash_us": "abc"},
        {"frame_flash_us": [["x", 1]]},
        {"frame_flash_us": [None]},
        {"frame_flash_us": [[100, math.inf]]},
        {"flash_us": {"a": 1}},
        {FLASH_KEY: {"width_us": "wide"}},
        "not a mapping",
    ],
)
def test_a_malformed_controller_record_gives_no_exception(controller):
    rec = record([100, 1600], [100, 1700], controller)
    assert record_flashes(rec) == ()


def test_a_malformed_or_decreasing_frame_list_is_not_used(caplog):
    rec = record(["a", "b"], [100, 1600], {FLASH_KEY: {"width_us": 12}})
    with caplog.at_level(logging.WARNING, logger="flopshot.analysis.flashes"):
        assert [f.start_us for f in record_flashes(rec)] == [100, 1600]
    assert any("not a list of numbers" in r.getMessage() for r in caplog.records)
    rec = record([1600, 100], [1600, 100], {FLASH_KEY: {"width_us": 12}})
    assert record_flashes(rec) == ()


def test_the_club_images_get_the_flashes_of_their_frame() -> None:
    flashes = [Flash(0, k, 1750 * k, 1750.0 * k + 6.0, 12) for k in range(8)]
    fields = {f: 0.0 for f in ClubObservation.__dataclass_fields__}
    clubs = tuple(
        ClubObservation(
            **{
                **fields,
                "camera": "a",
                "frame": 0,
                "x": x,
                "y": 700.0,
                "box_x_min": x - 5.0,
                "box_x_max": x + 5.0,
                "box_y_min": 690.0,
                "box_y_max": 710.0,
                "confidence": 0.9,
                "image_frame": 3,
            }
        )
        for x in (20.0, 60.0)
    )
    own = {3: (0, 1, 2, 3), 4: (4, 5, 6, 7)}
    assert [c.flash for c in club_images(clubs, flashes, own)] == [2, 3]  # not 6 and 7


# ---------------------------------------------------------------- the checks of the fit


def test_the_microphone_catches_a_launch_time_of_another_flash():
    """The launch time of the images one flash period (1750 us) late contradicts the microphone;
    the true time does not. The values do not change."""
    fit = perfect_shot().fit
    mic = LAUNCH_US - S.contact_half_us
    good = with_checks(fit, mic, None, S)
    assert good.checks.mic_contradiction is False
    assert good.checks.mic_launch_difference_us == pytest.approx(0.0, abs=1e-6)
    late = with_checks(replace(fit, launch_us=LAUNCH_US + 1750.0), mic, None, S)
    assert late.checks.mic_contradiction is True and late.checks.mic_launch_z > 5.0
    assert late.ball_speed_mps == fit.ball_speed_mps and late.status == "ok"
    assert with_checks(fit, None, None, S).checks.mic_contradiction is None


def test_the_radar_catches_a_wrong_speed():
    """A speed that is wrong by the ratio of two flash spacings (section 8.4)."""
    fit = perfect_shot().fit
    radar = RadarValues(ball_speed_mps=60.0, ball_speed_sigma_mps=1.0)
    assert with_checks(fit, None, radar, S).checks.radar_contradiction is False
    wrong = with_checks(replace(fit, ball_speed_mps=90.0), None, radar, S)
    assert wrong.checks.radar_contradiction is True
    assert wrong.checks.radar_ball_difference == pytest.approx(0.5)
    # Without the uncertainty of the radar there is a difference and no decision.
    no_sigma = replace(radar, ball_speed_sigma_mps=None)
    checks = with_checks(fit, None, no_sigma, S).checks
    assert checks.radar_ball_difference is not None and checks.radar_contradiction is None


def test_a_bounce_has_no_radar_check():
    fit = replace(perfect_shot().fit, model="bounce", bounce_us=LAUNCH_US + 2000.0)
    checks = with_checks(fit, LAUNCH_US - S.contact_half_us, RadarValues(None, None, 90.0, 1.0), S)
    assert checks.checks.radar_contradiction is None and checks.checks.mic_contradiction is False


# ---------------------------------------------------------------- the input types


def test_the_analysis_input_has_the_defaults_of_section_6_4():
    rec = record([0], [0])
    inp = AnalysisInput(rec, None, Labels())
    assert inp.movement == MovementStatus("not_run")
    assert inp.settings.version == SETTINGS_VERSION
    assert inp.tee_zones == {}
    assert inp.radar is None and inp.sound_delay_us is None
    with pytest.raises(ValueError):
        MovementStatus("shaken")  # type: ignore[arg-type]


def test_the_microphone_is_not_evidence_by_default():
    # Until the check with real shots (issues #122 and #221).
    assert S.mic_hint is False
