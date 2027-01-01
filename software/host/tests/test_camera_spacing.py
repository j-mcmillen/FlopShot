"""The expected camera spacing (issue #658) in the core: the start, "Continue" and "Calculate now"
of the pictures of the board, for units with 250 mm and with 350 mm between the cameras."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_board_capture import BoardRig, Images, offer, paused

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.capture import PictureFolder, capture_info
from flopshot.calibration.flash_pictures import FlashCapture
from flopshot.calibration.result import Optics
from flopshot.calibration.solve import DEFAULT_SETTINGS
from flopshot.calibration.store import get_active_calibration_result
from flopshot.core import commands as cmd
from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig

POSES = 22


def rendered(baseline_m: float) -> list[Images]:
    renderer = FastBoardRenderer(calibration_rig(baseline_m=baseline_m))
    return [images for _, images in renderer.pictures(board_poses(POSES, seed=3), seed=1)]


@pytest.fixture(scope="module")
def pictures() -> list[Images]:
    """Of a unit with 350 mm."""
    return rendered(0.35)


@pytest.fixture
def t(tmp_path: Path) -> BoardRig:
    return BoardRig(tmp_path)


def spacing(t: BoardRig) -> float | None:
    capture = t.board._capture
    assert capture is not None
    return capture.settings.mechanical_baseline_m


def test_a_unit_with_350_mm_from_the_start_to_the_result(
    t: BoardRig, pictures: list[Images]
) -> None:
    """The trial calculation says "enough", and the final calculation accepts the pictures."""
    t.begin(camera_spacing_m=0.35)
    for images in pictures:
        t.pose(images)
        if t.board.phase != "move":
            break
    event = t.last()
    assert event.phase == "done", event.text
    assert event.pairs < POSES  # the guidance ended the cycle, not the last picture
    result = get_active_calibration_result(t.cal.calibration_root)
    assert result is not None and result.calibration_id == event.calibration_id
    assert result.baseline_check is not None and result.stereo is not None
    assert result.baseline_check["mechanical_m"] == 0.35
    assert result.stereo.baseline_m == pytest.approx(0.35, abs=0.001)


def test_a_wrong_value_ends_the_pictures_and_calculate_now_corrects_it(
    t: BoardRig, pictures: list[Images]
) -> None:
    """The first use of a unit with 350 mm: the field has 250 mm. More flashes do not help."""
    t.begin()
    for images in pictures:
        t.pose(images)
        if t.board.phase != "move":
            break
    event = t.last()
    assert event.phase == "failed" and event.pairs < POSES, event.text
    assert {r.code for r in event.result.refusals()} == {"baseline"}
    t.core.handle(cmd.EndBoardCapture(True, camera_spacing_m=0.35))
    t.rig.run_jobs()
    assert t.last().phase == "done", t.last().text


def test_the_start_uses_the_default_or_the_given_value(t: BoardRig) -> None:
    t.begin()
    assert spacing(t) == 0.25
    t.core.handle(cmd.EndBoardCapture())
    t.begin(camera_spacing_m=0.35)
    assert spacing(t) == 0.35


def test_a_refused_unit_is_accepted_with_its_own_value(
    pictures: list[Images], tmp_path: Path
) -> None:
    """The way of the user: refused with 250 mm, the new value, "Calculate now"."""
    info = capture_info(DEFAULT_BOARD, {"a": 0, "b": 0}, Optics())
    capture = FlashCapture(DEFAULT_BOARD, PictureFolder(tmp_path / "pictures", info))
    assert capture.settings == DEFAULT_SETTINGS
    for images in pictures[:14]:  # less than the guidance needs for its trial calculation
        offer(capture, images)
    store = tmp_path / "store"
    solved = capture.solve(jackknife=False, calibration_root=store)
    assert {r.code for r in solved.result.refusals()} == {"baseline"} and solved.stored is None
    assert capture.use_spacing(0.25) is False and capture.use_spacing(0.35) is True
    solved = capture.solve(jackknife=False, calibration_root=store)
    assert not solved.result.refused and solved.stored is not None


def test_continue_uses_the_new_value(t: BoardRig, pictures: list[Images]) -> None:
    paused(t, pictures)
    t.begin(resume=True)
    assert spacing(t) == 0.25 and "camera spacing" not in t.last().text
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.05)
    t.arm()
    t.begin(resume=True, camera_spacing_m=0.35)
    assert t.board.phase == "start" and spacing(t) == 0.35
    assert "new expected camera spacing: 350.0 mm" in t.last().text


def test_calculate_now_uses_the_new_value(t: BoardRig, pictures: list[Images]) -> None:
    paused(t, pictures)
    t.core.handle(cmd.EndBoardCapture(True, camera_spacing_m=0.35))
    t.rig.run_jobs()
    assert t.last().phase == "failed" and spacing(t) == 0.35  # one picture is not sufficient
    assert "new expected camera spacing: 350.0 mm" in t.rig.messages("info")[-1]
    t.core.handle(cmd.EndBoardCapture(True))  # no value: no change
    t.rig.run_jobs()
    assert spacing(t) == 0.35


@pytest.mark.parametrize("value", [0.0, -0.25, 0.09, 0.61, 250.0, float("nan")])
def test_a_value_out_of_the_range_is_refused(
    t: BoardRig, pictures: list[Images], value: float
) -> None:
    text = "The camera spacing must be 100 mm to 600 mm."
    t.begin(camera_spacing_m=value)
    assert t.board.phase == "off" and text in t.last().text
    t.arm()
    paused(t, pictures)
    t.core.handle(cmd.EndBoardCapture(True, camera_spacing_m=value))
    assert t.board.phase == "paused" and text in t.last().text and spacing(t) == 0.25
    t.begin(resume=True, camera_spacing_m=value)
    assert t.board.phase == "paused" and text in t.last().text and spacing(t) == 0.25
