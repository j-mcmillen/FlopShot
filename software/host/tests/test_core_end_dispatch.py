"""The dispatch of the session end (``Core._end_dispatch``): which input is handled in which
step. The sequence of the steps has its own tests (issues #243, #293, #339 and #406)."""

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
from flopshot.core.core import _EndStep, _OgsMessage, _OgsSend, _OgsStatus
from flopshot.core.jobs import JobDone
from flopshot.output.integration import OpenGolfSimSnapshot
from flopshot.output.sendstate import SendEvent
from flopshot.storage import labels as lab
from flopshot.storage.disk import DiskLevel, DiskStatus
from flopshot.storage.reference import ReferenceSettings
from flopshot.storage.writer import WriteResult

CAPTURE, OUTPUT, LAST = _EndStep.CAPTURE, _EndStep.OUTPUT, _EndStep.LAST
#: The commands of the mode and of the reference data (issue #140): handled in each step.
REFERENCE = {
    "mode",
    "reference settings",
    "reference entry",
    "reference undo",
    "reference edit",
}


def _inputs(rig: Rig) -> dict[str, object]:
    frame = Frame("a", 0, 5, np.zeros((8, 16), dtype=np.uint8), "png-gray8", 16, 8)
    labels = lab.new_labels("7i", "normal", "Jordan", "2026-12-21T10:00:00Z")
    folder = rig.session.folder
    return {
        "frame": FrameExpired(frame),
        "labels": cmd.EditRecordLabels(1, "shot", labels, 1),
        "annotations": cmd.EditRecordAnnotations(1, "shot", None, Future(), folder),
        "mode": cmd.SetMode("opengolfsim"),
        "reference settings": cmd.SetReferenceSettings(ReferenceSettings(ball="rpt")),
        "reference entry": cmd.EnterReference(None),
        "reference undo": cmd.UndoReference(),
        "reference edit": cmd.EditRecordReference(1, "shot", None, Future(), folder),
        "ogs status": _OgsStatus(OpenGolfSimSnapshot(False, False, "h", 1, "off", "")),
        "ogs message": _OgsMessage("info", "x"),
        "ogs send": _OgsSend(SendEvent(1, "sent", "sent")),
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
        (
            CAPTURE,
            False,
            {"frame", "labels", "annotations", "ogs status", "ogs message", "ogs send"},
        ),
        (
            CAPTURE,
            True,
            {
                "frame",
                "labels",
                "annotations",
                "ogs status",
                "ogs message",
                "ogs send",
                "written",
                "live message",
                "live failed",
            },
        ),
        (OUTPUT, False, {"labels", "annotations", "ogs status", "ogs message", "ogs send"}),
        (OUTPUT, True, {"labels", "annotations", "ogs status", "ogs message", "ogs send"}),
        (LAST, False, {"labels", "annotations"}),
        (LAST, True, {"labels", "annotations"}),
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
    assert seen == handled | REFERENCE


def test_the_session_end_handles_the_inputs_in_their_order(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    for text in ("1", "2", "3"):
        rig.core.put(_OgsMessage("info", text))
    rig.core.end_session()
    assert [m.text for m in rig.of(out.Message) if m.source == "opengolfsim"] == ["1", "2", "3"]


@pytest.mark.parametrize("written", [True, False])
def test_the_output_gets_only_a_record_that_was_written(tmp_path: Path, written: bool) -> None:
    """A fake OpenGolfSim output (no connection)."""
    rig = Rig(tmp_path)
    rig.ready()
    given: list[tuple[int, Path]] = []

    class Output:
        def __call__(self, record: Any) -> None:
            pass

        def on_analysis_written(self, record: Any, folder: Path) -> None:
            given.append((record.number, folder))

    rig.core.opengolfsim = Output()  # type: ignore[assignment]
    for camera in ("a", "b"):
        rig.frame(camera, 5.031)  # type: ignore[arg-type]
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    assert [r.number for r in rig.writer.records] == [1]
    folder = rig.session.records_dir / "0001_shot"
    error = None if written else "the disk is full (test)"
    # A record that was not written can have a path: the folder of the part that was written.
    rig.core.handle(WriteResult("shot", 1, written, folder, error, 0.1))
    assert given == ([(1, folder)] if written else [])
    assert len(rig.of(out.RecordWritten)) == 1 and rig.messages("warning") == []
