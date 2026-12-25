"""A label change of the shot browser at the session end (issue #406).

An ``EditRecordLabels`` that comes in a late step of the session end gets its answer, and the
storage writer writes the change: the writer is open until ``finish_session``.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig
from test_live_analysis import APP, _build_from_example

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.analysis import LiveAnalysis
from flopshot.core.config import CoreConfig
from flopshot.core.core import finish_session
from flopshot.core.labelling import OPEN
from flopshot.storage import labels as lab
from flopshot.storage.reader import read_labels
from flopshot.storage.writer import StorageWriter

UTC = "2026-12-24T10:00:00.000000Z"
REQUEST = 7


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    """A core rig with the real storage writer and one shot record that is written."""
    # The wait for the live analysis ends when the work is done. The limit is long, for a slow
    # computer.
    rig = Rig(tmp_path, config=CoreConfig(end_grace_s=0.0, live_analysis_close_s=60.0))
    writer = StorageWriter(rig.session.folder, rig.session.events, on_result=rig.core.put)
    writer.start()
    rig.core._writer = writer
    rig.ready()
    rig.frame("a", 5.035)
    rig.frame("b", 5.035)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    writer.wait_idle(10.0)
    assert _record(rig).is_dir()
    yield rig
    writer.close(10.0)


def _record(rig: Rig) -> Path:
    return rig.session.records_dir / "0001_shot"


def _edit(labels: lab.Labels, club: str, request: int = REQUEST) -> cmd.EditRecordLabels:
    new = lab.set_field(labels, "club", club, lab.BROWSER, UTC)
    return cmd.EditRecordLabels(1, "shot", new, request)


def _put_at(rig: Rig, place: str, *commands: cmd.EditRecordLabels) -> None:
    """Put the commands in the inbox when the session end is at ``place``."""

    def put() -> None:
        for command in commands:
            rig.core.put(command)

    class Output:
        """A fake OpenGolfSim output (no connection)."""

        def flush(self, _timeout: float) -> None:
            if place == "output flush":
                put()

        def close(self) -> None:
            if place == "output close":
                put()

    if place.startswith("output") or place == "analysis":
        rig.core.opengolfsim = Output()  # type: ignore[assignment]
    if place.startswith("output"):
        return
    # The first job runner closes after the last read of the step CAPTURE, and the disk job
    # runner closes after the output. The step LAST reads the inbox after both. The live
    # analysis closes after the last read of its wait and before the first read of OUTPUT.
    jobs: Any = rig.core.analysis if place == "analysis" else getattr(rig, place)
    real_close = jobs.close

    def close(timeout: float | None = None) -> None:
        put()
        real_close(timeout)

    jobs.close = close


def _answers(rig: Rig) -> list[tuple[int, int, bool]]:
    return [(a.number, a.request, a.ok) for a in rig.of(out.LabelEditResult)]


def _live(rig: Rig) -> None:
    """The live analysis is on: the real thread, with an example result for each record."""
    rig.core.analysis = LiveAnalysis(
        rig.session.folder,
        app=APP,
        session_id=rig.session.session_id,
        submit_write=rig.core._writer.submit_task,
        put=rig.core.put,
        detector_factory=lambda: None,
        analyse=lambda _session, folder, _record: _build_from_example(int(folder.name[:4])),
    )


def _record_steps(rig: Rig) -> list[str]:
    """The steps of the session end that read a label change (filled during the end)."""
    steps: list[str] = []
    real_dispatch = rig.core._end_dispatch

    def dispatch(item: object, step: Any) -> None:
        if isinstance(item, cmd.EditRecordLabels):
            steps.append(step.name)
        real_dispatch(item, step)

    rig.core._end_dispatch = dispatch  # type: ignore[method-assign]
    return steps


PLACES = ["link_jobs", "output flush", "output close", "disk_jobs"]


@pytest.mark.parametrize("place", PLACES)
def test_a_label_change_in_a_late_step_is_answered_and_written(rig: Rig, place: str) -> None:
    _put_at(rig, place, _edit(read_labels(_record(rig)), "DR"))
    rig.core.end_session()
    assert _answers(rig) == [(1, REQUEST, True)]
    finish_session(rig.core._writer, rig.session)
    labels = read_labels(_record(rig))
    assert (labels.club, labels.history[-1].source) == ("DR", lab.BROWSER)


@pytest.mark.parametrize("place", PLACES)
def test_an_old_label_change_in_a_late_step_is_refused(rig: Rig, place: str) -> None:
    """Two changes from the same labels: the first is written, the second gets a refusal."""
    before = read_labels(_record(rig))
    _put_at(rig, place, _edit(before, "DR", 1), _edit(before, "9i", 2))
    rig.core.end_session()
    assert _answers(rig) == [(1, 1, True), (1, 2, False)]
    finish_session(rig.core._writer, rig.session)
    assert read_labels(_record(rig)).club == "DR"


@pytest.mark.parametrize("place", ["output flush", "disk_jobs"])
def test_a_label_change_in_a_late_step_with_a_closed_writer_is_refused(
    rig: Rig, place: str
) -> None:
    _put_at(rig, place, _edit(read_labels(_record(rig)), "DR"))
    rig.core._writer.close(10.0)
    rig.core.end_session()
    assert _answers(rig) == [(1, REQUEST, False)]
    assert "not written" in rig.of(out.LabelEditResult)[0].text
    assert read_labels(_record(rig)).club == "7i"


@pytest.mark.parametrize(
    ("place", "step"),
    [
        ("analysis", "OUTPUT"),  # the read before the flush of the output
        ("output flush", "OUTPUT"),
        ("output close", "OUTPUT"),
        ("disk_jobs", "LAST"),
    ],
)
def test_a_label_change_in_a_late_step_with_the_live_analysis_on(
    rig: Rig, place: str, step: str
) -> None:
    _live(rig)
    steps = _record_steps(rig)
    _put_at(rig, place, _edit(read_labels(_record(rig)), "DR"))
    rig.core.end_session()
    assert steps == [step]
    # The session end waited for the live result of the record.
    assert [(a.number, a.ok) for a in rig.of(out.AnalysisWritten)] == [(1, True)]
    assert _answers(rig) == [(1, REQUEST, True)]
    finish_session(rig.core._writer, rig.session)
    labels = read_labels(_record(rig))
    assert (labels.club, labels.history[-1].source) == ("DR", lab.BROWSER)


@pytest.mark.parametrize("live", [False, True])
def test_a_label_change_of_a_record_that_the_session_end_completes(rig: Rig, live: bool) -> None:
    """The shot is open at the session end (camera b gave no frame). The session end completes
    its record, and the label change comes in the step LAST."""
    if live:
        _live(rig)
    rig.frame("a", 7.035)
    rig.feed(rig.lines(2, 7.0), at_s=7.2)
    entry = rig.core.labels.get(2)
    assert entry is not None and entry.state == OPEN
    folder = rig.session.records_dir / "0002_shot"
    steps = _record_steps(rig)
    new = lab.set_field(entry.labels, "club", "DR", lab.BROWSER, UTC)
    _put_at(rig, "disk_jobs", cmd.EditRecordLabels(2, "shot", new, REQUEST))
    rig.core.end_session()
    assert steps == ["LAST"]
    assert _answers(rig) == [(2, REQUEST, True)]
    finish_session(rig.core._writer, rig.session)
    labels = read_labels(folder)
    assert (labels.club, labels.history[-1].source) == ("DR", lab.BROWSER)
    assert read_labels(_record(rig)).club == "7i"  # the other record did not change
