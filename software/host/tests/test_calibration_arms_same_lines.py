"""Issue #614: without ``ArmForCalibration``, the app sends the same commands as before it.

``data/lines_before_issue_614.json`` has the commands of each flow below from the code before the
command (commit 7165e9d7, the merge of pull request 610). A later change that changes them with
intention makes the file again: ``FLOPSHOT_WRITE_LINES=1 pytest`` with this file."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from itertools import groupby
from pathlib import Path

import pytest
from test_board_capture import BoardRig, Images, pictures  # noqa: F401
from test_no_gate_calibration import _calibrations
from test_tee_start_lost_stop import _session
from test_watch_light import LightRig

from flopshot.core import commands as cmd

LINES = Path(__file__).parent / "data" / "lines_before_issue_614.json"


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
    name = flow.__name__.strip("_")
    known = json.loads(LINES.read_text(encoding="utf-8")) if LINES.exists() else {}
    if os.environ.get("FLOPSHOT_WRITE_LINES"):
        text = json.dumps({**known, name: lines}, indent=1, sort_keys=True)
        LINES.write_text(text + "\n", encoding="utf-8")
        return
    assert lines == known[name]
