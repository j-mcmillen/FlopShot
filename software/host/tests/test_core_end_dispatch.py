"""The dispatch of the session end (``Core._end_dispatch``): which input is handled in which
step. The sequence of the steps has its own tests (issues #243, #293 and #339)."""

from __future__ import annotations

from concurrent.futures import Future
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import Rig

from flopshot.cameras.interface import Frame
from flopshot.cameras.service import CameraEvent, FrameExpired
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.analysis import LiveFailed, LiveMessage
from flopshot.core.core import _EndStep, _OgsMessage, _OgsStatus
from flopshot.core.jobs import JobDone
from flopshot.output.integration import OpenGolfSimSnapshot
from flopshot.storage import labels as lab
from flopshot.storage.disk import DiskLevel, DiskStatus
from flopshot.storage.writer import WriteResult

CAPTURE, OUTPUT, LAST = _EndStep.CAPTURE, _EndStep.OUTPUT, _EndStep.LAST


def _inputs(rig: Rig) -> dict[str, object]:
    frame = Frame("a", 0, 5, np.zeros((8, 16), dtype=np.uint8), "png-gray8", 16, 8)
    labels = lab.new_labels("7i", "normal", "Jordan", "2026-12-21T10:00:00Z")
    folder = rig.session.folder
    return {
        "frame": FrameExpired(frame),
        "labels": cmd.EditRecordLabels(1, "shot", labels, 1),
        "annotations": cmd.EditRecordAnnotations(1, "shot", None, Future(), folder),
        "ogs status": _OgsStatus(OpenGolfSimSnapshot(False, False, "h", 1, "off", "")),
        "ogs message": _OgsMessage("info", "x"),
        "written": WriteResult("shot", 1, False, None, "x", 0.0),
        "live message": LiveMessage("info", "x"),
        "live failed": LiveFailed(1, "x"),
        # Never handled at the session end:
        "job": JobDone("disk", DiskStatus(folder, 1, 500 * 10**9, DiskLevel.CRITICAL)),
        "command": cmd.Ready(),
        "camera": CameraEvent("a", "error", 1, "x"),
    }


@pytest.mark.parametrize(
    ("step", "live", "handled"),
    [
        (CAPTURE, False, {"frame", "labels", "annotations", "ogs status", "ogs message"}),
        (
            CAPTURE,
            True,
            {
                "frame",
                "labels",
                "annotations",
                "ogs status",
                "ogs message",
                "written",
                "live message",
                "live failed",
            },
        ),
        (OUTPUT, False, {"annotations", "ogs status", "ogs message"}),
        (OUTPUT, True, {"annotations", "ogs status", "ogs message"}),
        (LAST, False, {"annotations"}),
        (LAST, True, {"annotations"}),
    ],
)
def test_the_inputs_that_a_step_handles(
    tmp_path: Path, step: Any, live: bool, handled: set[str]
) -> None:
    rig = Rig(tmp_path)
    if live:
        rig.core.analysis = object()  # type: ignore[assignment]  # only "on" or "off" counts
    seen = set()
    for name, item in _inputs(rig).items():
        rig.events.clear()
        before = (len(rig.writer.items), len(rig.writer.task_names), len(rig.arm_jobs.tags))
        rig.core._end_dispatch(item, step)
        after = (len(rig.writer.items), len(rig.writer.task_names), len(rig.arm_jobs.tags))
        if rig.events or after != before:
            seen.add(name)
    assert seen == handled


def test_the_session_end_handles_the_inputs_in_their_order(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    for text in ("1", "2", "3"):
        rig.core.put(_OgsMessage("info", text))
    rig.core.end_session()
    assert [m.text for m in rig.of(out.Message) if m.source == "opengolfsim"] == ["1", "2", "3"]
