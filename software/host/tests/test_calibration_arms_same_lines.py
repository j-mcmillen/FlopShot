"""Issue #614: without ``ArmForCalibration``, the app sends the same commands as before it.

``BEFORE`` has the commands of each flow below, from this file with the code before the command
(commit 7165e9d7, the merge of pull request 610). A later change that changes them with intention
changes ``BEFORE``: the message of the failed test has the new lines."""

from __future__ import annotations

from collections.abc import Callable
from itertools import groupby
from pathlib import Path

import pytest
from test_board_capture import BoardRig, Images, pictures  # noqa: F401
from test_no_gate_calibration import _calibrations
from test_tee_start_lost_stop import _session
from test_watch_light import LightRig

from flopshot.core import commands as cmd


def _with_tee_zones(tmp_path: Path, images: list[Images]) -> list[str]:
    return _session(tmp_path)


def _no_tee_watcher(tmp_path: Path, images: list[Images]) -> list[str]:
    t = LightRig(tmp_path)
    t.arm()
    t.do(cmd.UserActivity(), cmd.Ready(), cmd.ManualTrigger(), cmd.Stop())
    t.idle()
    t.do(cmd.BenchArm(10, True), cmd.Stop())
    t.idle()
    t.tick(2.0)
    t.arm()
    t.tick(400.0)
    return t.sent()


def _setup_preview(tmp_path: Path, images: list[Images]) -> list[str]:
    t = LightRig(tmp_path)
    t.arm()
    t.do(cmd.SetPreview(True), cmd.Ready())  # refused
    t.idle()
    t.do(cmd.SetWatchLight("preview", True))
    t.lit()
    t.do(cmd.SetWatchLight("preview", False), cmd.SetPreview(False))
    t.idle()
    t.arm()
    return t.sent()


def _focus_step(tmp_path: Path, images: list[Images]) -> list[str]:
    t = LightRig(tmp_path)
    t.arm()
    t.do(cmd.SetFocusStep(True), cmd.Ready())  # a stop, then a refusal
    t.idle()
    t.do(cmd.SetWatchLight("calibration", True))
    t.lit()
    t.do(cmd.SetFocusStep(False))
    t.idle()
    t.do(cmd.Ready())
    return t.sent()


def _calibration_windows(tmp_path: Path, images: list[Images]) -> list[str]:
    """The focus step, the pictures of the board, a session calibration."""
    return _calibrations(tmp_path, images)


def _pause_of_the_pictures(tmp_path: Path, images: list[Images]) -> list[str]:
    """A pause does not stop an arm of the tee watcher."""
    t = BoardRig(tmp_path)
    t.begin()
    t.pose(images[0])
    t.core.board._pause("")
    t.wait(1.0)
    t.core.handle(cmd.EndBoardCapture(False))
    t.wait(1.0)
    return t.sent()


#: "<number> x <command>", in their sequence.
BEFORE: dict[str, list[str]] = {
    "calibration_windows": [
        "1 x get",
        "1 x stop",
        "1 x get",
        "1 x set camera_sync delay",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 40",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x get",
        "1 x set watch_hz 0",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 40",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x ready 300",
        "1 x get",
        "1 x set cal_flash_count 4",
        "1 x set cal_flash_period_us 450",
        "4 x calframes 1",
        "1 x stop",
        "1 x get",
        "1 x set cal_flash_count 8",
        "1 x set cal_flash_period_us 1500",
        "1 x get",
        "1 x set watch_hz 0",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 40",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x ready 300",
        "1 x get",
        "1 x set cal_flash_count 4",
        "1 x set cal_flash_period_us 450",
        "2 x calframes 1",
        "1 x get",
        "1 x set cal_flash_count 8",
        "1 x set cal_flash_period_us 1500",
        "1 x calframes 8",
        "1 x stop",
    ],
    "focus_step": [
        "1 x get",
        "1 x stop",
        "1 x get",
        "1 x ready 300",
        "1 x stop",
        "1 x get",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 12",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x ready 300",
        "1 x stop",
        "1 x get",
        "1 x set ball_gate 0",
        "1 x set watch_hz 0",
        "1 x set watch_flash_div 0",
        "1 x ready 300",
    ],
    "no_tee_watcher": [
        "1 x get",
        "1 x stop",
        "1 x get",
        "2 x ready 300",
        "1 x trig",
        "1 x stop",
        "1 x ready bench 10",
        "1 x stop",
        "1 x get",
        "1 x ready 300",
    ],
    "pause_of_the_pictures": [
        "1 x get",
        "1 x stop",
        "1 x get",
        "1 x set camera_sync delay",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 40",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x get",
        "1 x set watch_hz 0",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 40",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x ready 300",
        "1 x get",
        "1 x set cal_flash_count 4",
        "1 x set cal_flash_period_us 450",
        "2 x calframes 1",
        "1 x get",
        "1 x set cal_flash_count 8",
        "1 x set cal_flash_period_us 1500",
    ],
    "setup_preview": [
        "1 x get",
        "1 x stop",
        "1 x get",
        "1 x ready 300",
        "1 x stop",
        "1 x get",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 12",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x ready 300",
        "1 x stop",
        "1 x get",
        "1 x set ball_gate 0",
        "1 x set watch_hz 0",
        "1 x set watch_flash_div 0",
        "1 x ready 300",
    ],
    "with_tee_zones": [
        "1 x get",
        "1 x stop",
        "1 x get",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 12",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x get",
        "1 x set watch_hz 0",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 12",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x ready 300",
        "6 x ball present",
        "1 x stop",
        "1 x get",
        "1 x set watch_hz 0",
        "1 x set watch_flash_div 2",
        "1 x set watch_hz 19",
        "1 x set watch_flash_width_us 12",
        "1 x set ball_gate 1",
        "1 x set ball_hold_s 120",
        "1 x ready 300",
        "1 x ball present",
    ],
}

FLOWS: list[Callable[[Path, list[Images]], list[str]]] = [
    _with_tee_zones,
    _no_tee_watcher,
    _setup_preview,
    _focus_step,
    _calibration_windows,
    _pause_of_the_pictures,
]


@pytest.mark.parametrize("flow", FLOWS, ids=lambda f: f.__name__.strip("_"))
def test_the_commands_are_those_of_before(
    tmp_path: Path,
    pictures: list[Images],  # noqa: F811
    flow: Callable[[Path, list[Images]], list[str]],
) -> None:
    lines = [f"{len(list(same))} x {c}" for c, same in groupby(flow(tmp_path, pictures))]
    assert lines == BEFORE[flow.__name__.strip("_")]
