"""The dataset tools with sessions of the simulator (core threads, real storage writer):
the running session (lock held), edits through the core, statistics and export."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
from integration_rig import SimSetup, session_folder, start_app

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp
from flopshot.dataset import (
    DataIndex,
    Editor,
    LabelEdit,
    export_manifest,
    session_stats,
    write_csv,
    write_report,
)
from flopshot.dataset.export import read_manifest
from flopshot.storage.model import Labels
from flopshot.storage.reader import read_labels


class AppSession:
    """The RunningSession of the UI: the session folder and the core command."""

    def __init__(self, app: CaptureApp) -> None:
        self.app = app

    @property
    def folder(self) -> Path:
        assert self.app.session is not None
        return self.app.session.folder

    def submit_labels(self, number: int, kind: str, labels: Labels) -> None:
        self.app.command(cmd.EditRecordLabels(number, kind, labels))


def _wait(pred: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return
        time.sleep(0.02)
    raise AssertionError("timeout")


def test_running_session_with_the_simulator(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_app(tmp_path, sim_setup)
    ctl = sim_setup.server.controller
    ctl.test_ready()
    for k in range(3):
        _wait(lambda: ctl.inject_shot("radar"))
        events.wait(out.RecordCompleted, k + 1, pred=lambda e: e.kind == "shot")
        time.sleep(0.3)  # radar window and lock-out of the simulator
    app.command(cmd.ManualTrigger())
    events.wait(out.RecordCompleted, 4, pred=lambda e: e.kind == "shot")
    events.wait(out.RecordWritten, 4)
    folder = session_folder(tmp_path)

    index = DataIndex(tmp_path)
    (summary,) = index.sessions()
    assert summary.is_running and summary.end_utc is None and summary.records == 4
    records = index.records([folder])
    assert [r.trigger for r in records] == ["radar", "radar", "radar", "manual"]
    assert all(r.verdict == "pass" and r.real_shot for r in records)

    # Without the running session, the editor must refuse: the app holds the lock.
    refused = Editor(index).apply(records[:1], LabelEdit("club", "DR"))
    assert not refused.ok and read_labels(records[0].folder).club == "7i"

    # Through the core: a bulk edit and a report.
    editor = Editor(index, AppSession(app))
    result = editor.apply(records[:2], LabelEdit("club", "DR"))
    assert len(result.submitted) == 2 and result.ok
    events.wait(out.LabelsChanged, 2, pred=lambda e: e.labels.club == "DR")
    editor.mark_bad(records[2:3], True)
    events.wait(out.LabelsChanged, pred=lambda e: e.labels.bad_capture)
    _wait(lambda: read_labels(records[2].folder).bad_capture)
    counts = events.wait(out.SessionCountsEvent, pred=lambda e: e.ball_images_in_a_row == 0)[-1]
    index.refresh(folder)
    records = index.records([folder])
    assert [r.club for r in records] == ["DR", "DR", "7i", "7i"]
    assert records[2].bad_capture

    # The statistics agree with the session row of the app.
    stats = session_stats(records)
    assert stats.attempts == counts.attempts == 3
    assert stats.ball_images_in_a_row == counts.ball_images_in_a_row == 0
    assert stats.first_trigger_complete == counts.first_trigger_complete == 3
    assert stats.trigger_counts == {"radar": 3, "manual": 1}

    app.command(cmd.MissedShot())
    events.wait(out.RecordCompleted, pred=lambda e: e.kind == "missed", timeout=20)
    info = app.end()
    assert info is not None

    # The session ended: the editor writes it directly now; undo reverts the bulk edit.
    (summary,) = index.sessions()
    assert not summary.is_running and summary.end_utc is not None
    index.refresh(folder)
    records = index.records([folder])
    assert [r.kind for r in records] == ["shot"] * 4 + ["missed"]
    editor = Editor(index)
    undo = editor.undo(records[0])
    assert undo.ok and undo.written[0].club == "7i"
    assert read_labels(records[1].folder).club == "DR"

    stats = session_stats(index.records([folder]))
    assert (stats.records, stats.shots, stats.missed, stats.bad_captures) == (5, 4, 1, 1)
    csv_path = write_csv([stats], tmp_path / "out" / "stats.csv")
    assert csv_path.read_text("utf-8").count("\n") == 2
    report = write_report([stats], records)
    assert report.parent == tmp_path / "reports" and report.read_text("utf-8").count("<svg") == 4

    # Export, both modes.
    copied = export_manifest(records, tmp_path / "export", True)
    lines = read_manifest(copied.manifest)
    assert len(lines) == 5
    shot = lines[0]
    assert len(shot["files"]["images"]) == 2
    radar = np.load(tmp_path / "export" / shot["files"]["radar_npy"])
    assert radar.shape == (shot["radar"]["n"], 2)
    assert shot["radar"]["trigger_us"] is not None
    checks = json.loads((records[0].folder / "shot.json").read_text("utf-8"))["checks"]
    lead = {r["name"]: r["value"] for r in checks["results"]}["detection_before_impact"]
    assert shot["radar"]["detection_lead_us"] == lead
    missed = lines[4]
    assert missed["kind"] == "missed" and missed["files"]["detector_npy"] is not None
    only = export_manifest(records, tmp_path / "manifest", False)
    assert only.count == 5 and only.files_copied == 0
