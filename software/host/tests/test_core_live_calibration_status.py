"""The event ``LiveCalibrationStatus`` of the core (issue #411): when it comes, and the rule
that an equal state gives no second event."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import Rig, ball_image

from flopshot.calibration.store import save_camera_calibration
from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.analysis import (
    MODE_FULL,
    MODE_NO_SESSION,
    MODE_NOMINAL,
    REASON_CAMERA_CALIBRATION_MISMATCH,
    REASON_NO_CAMERA_CALIBRATION,
    REASON_NO_SESSION_CALIBRATION,
    LiveAnalysis,
    LiveCalibration,
    LiveCalibrationState,
    LiveSummary,
    LiveWrite,
    task_name,
)
from flopshot.core.calibration import TAG_CAL_SOLVE
from flopshot.core.core import _EndStep
from flopshot.core.jobs import JobDone
from flopshot.storage.model import AppInfo
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result

NOMINAL = LiveCalibration(MODE_NOMINAL, REASON_NO_CAMERA_CALIBRATION, "No camera calibration.")
NO_SESSION = LiveCalibration(
    MODE_NO_SESSION, REASON_NO_SESSION_CALIBRATION, "No session calibration.", "cam-1"
)
FULL = LiveCalibration(MODE_FULL, calibration_id="cam-1", session_calibration_id="sc-1")
MISMATCH = LiveCalibration(MODE_NOMINAL, REASON_CAMERA_CALIBRATION_MISMATCH, "Another size.")


class FakeAnalysis(LiveAnalysis):
    """A live analysis without a thread. ``result``: the calibration of the next live result.
    ``checks``: for each ``check_calibration``, the ``calibration_id`` that session.json on the
    disk had at the call."""

    def __init__(self, rig: Rig) -> None:
        super().__init__(
            rig.session.folder,
            app=AppInfo.current(),
            submit_write=rig.writer.submit_task,
            put=rig.core.put,
        )
        self.checks: list[str | None] = []
        self.result: LiveCalibration | None = None

    def check_calibration(self) -> None:
        info = json.loads((self.session_folder / "session.json").read_text("utf-8"))
        self.checks.append(info.get("calibration_id"))

    def submit(self, number: int, record_dir: Path) -> tuple[bool, str | None]:
        summary = LiveSummary("ok", {}, None, 1, None)
        value = LiveWrite(number, record_dir, 1, record_dir / "analysis.json", summary, self.result)
        self._submit_write(lambda: value, name=task_name(number))
        return True, None


def _rig(tmp_path: Path) -> tuple[Rig, FakeAnalysis]:
    rig = Rig(tmp_path)
    analysis = FakeAnalysis(rig)
    rig.core.analysis = analysis
    return rig, analysis


def _states(rig: Rig) -> list[tuple[str, str, int | None]]:
    return [(e.mode, e.reason_code, e.number) for e in rig.of(out.LiveCalibrationStatus)]


def _shot(rig: Rig, number: int, t: float) -> None:
    for c in ("a", "b"):
        rig.frame(c, t + 0.035, image=ball_image())  # type: ignore[arg-type]
    rig.feed(rig.lines(number, t), at_s=t + 0.2)


def _stored_id(rig: Rig) -> str:
    """The identifier of the active camera calibration (the store makes it)."""
    result = rig.core.calibration.camera_result
    assert result is not None
    return str(result.calibration_id)


def test_the_start_gives_unknown_and_asks_the_analysis(tmp_path: Path) -> None:
    rig, analysis = _rig(tmp_path)
    rig.core.start()
    try:
        assert _states(rig) == [("unknown", "", None)]
        assert len(analysis.checks) == 1
        rig.core.put(LiveCalibrationState(NOMINAL))
    finally:
        rig.core.put(cmd.EndSession())
        assert rig.core.join(20.0)
    assert _states(rig) == [("unknown", "", None), (MODE_NOMINAL, NOMINAL.reason_code, None)]
    event = rig.of(out.LiveCalibrationStatus)[-1]
    assert event.text == NOMINAL.text and event.calibration_id is None


def test_a_session_without_the_live_analysis_gives_no_event(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    assert rig.core.analysis is None
    rig.core.start()
    rig.core.put(cmd.ReloadCameraCalibration())
    rig.core.put(cmd.EndSession())
    assert rig.core.join(20.0)
    assert _states(rig) == []
    assert "live calibration check" not in rig.writer.task_names


def test_an_equal_state_gives_no_second_event(tmp_path: Path) -> None:
    rig, _ = _rig(tmp_path)
    for cal in (NOMINAL, NOMINAL, NO_SESSION, NO_SESSION, FULL, NOMINAL):
        rig.core.handle(LiveCalibrationState(cal))
    assert [s[0] for s in _states(rig)] == [MODE_NOMINAL, MODE_NO_SESSION, MODE_FULL, MODE_NOMINAL]
    # Each other field counts: the reason, the text and the two identifiers.
    rig.events.clear()
    for cal in (
        MISMATCH,
        LiveCalibration(MODE_NOMINAL, MISMATCH.reason_code, "Another text."),
        FULL,
        LiveCalibration(MODE_FULL, calibration_id="cam-1", session_calibration_id="sc-2"),
        LiveCalibration(MODE_FULL, calibration_id="cam-2", session_calibration_id="sc-2"),
    ):
        rig.core.handle(LiveCalibrationState(cal))
    assert len(_states(rig)) == 5


def test_equal_shots_give_one_event_before_the_event_of_the_result(tmp_path: Path) -> None:
    rig, analysis = _rig(tmp_path)
    rig.ready()
    order: list[Any] = []

    class Output:
        def __call__(self, _record: Any) -> None:
            pass

        def on_tee_gate(self, _gate: Any) -> None:
            pass

        def on_analysis_written(self, record: Any, _folder: Path) -> None:
            order.append(("output", record.number))

    def note(event: Any) -> None:
        if isinstance(event, (out.LiveCalibrationStatus, out.AnalysisWritten)):
            order.append((type(event).__name__, event.number))

    rig.core.opengolfsim = Output()  # type: ignore[assignment]
    rig.core.add_listener(note)
    rig.core.handle(LiveCalibrationState(FULL))
    analysis.result = MISMATCH
    for n in (1, 2, 3):
        _shot(rig, n, 5.0 * n)
        rig.written()
    analysis.result = None  # a record that cannot be read: no state
    _shot(rig, 4, 20.0)
    rig.written()
    assert order == [
        ("LiveCalibrationStatus", None),
        ("LiveCalibrationStatus", 1),
        ("AnalysisWritten", 1),
        ("output", 1),
        ("AnalysisWritten", 2),
        ("output", 2),
        ("AnalysisWritten", 3),
        ("output", 3),
        ("AnalysisWritten", 4),
        ("output", 4),
    ]
    assert _states(rig)[-1] == (MODE_NOMINAL, REASON_CAMERA_CALIBRATION_MISMATCH, 1)
    assert analysis.checks == []  # nothing changed: no check


def test_a_result_that_is_older_than_the_last_check_starts_a_new_check(tmp_path: Path) -> None:
    """The analysis got the record before a session calibration: its result comes after the new
    state. The event of the record comes, then the analysis tells the state again."""
    rig, analysis = _rig(tmp_path)
    rig.ready()
    analysis.result = NO_SESSION
    _shot(rig, 1, 5.0)
    results = rig.writer.flush()
    for r in results:
        rig.core.handle(r)  # the record is WRITTEN: the analysis gets it
    held = rig.writer.queue[:]
    rig.writer.queue.clear()
    rig.core.live_calibration_changed()
    rig.written()
    assert len(analysis.checks) == 1
    rig.core.handle(LiveCalibrationState(FULL))
    rig.writer.queue.extend(held)
    rig.written()
    assert _states(rig) == [
        (MODE_FULL, "", None),
        (MODE_NO_SESSION, REASON_NO_SESSION_CALIBRATION, 1),
    ]
    assert len(analysis.checks) == 2
    rig.core.handle(LiveCalibrationState(FULL))
    assert _states(rig)[-1] == (MODE_FULL, "", None)


def test_a_camera_calibration_starts_a_check_after_the_write_of_session_json(
    tmp_path: Path,
) -> None:
    rig, analysis = _rig(tmp_path)
    rig.ready()
    for c in ("a", "b"):
        detail = {
            "device": {"name": c, "path": c, "serial": None},
            "settings": rig.frames.settings(c),  # type: ignore[arg-type]
        }
        rig.core.handle(CameraEvent(c, "connected", 5, f"Camera {c} is connected.", detail))  # type: ignore[arg-type]
    rig.written()
    assert analysis.checks == []  # no calibration: the cameras change nothing
    cal = synthetic_camera_calibration(
        place(Arrangement(0.25, "toed"), 0.60).rig, calibration_id="cam-1"
    )
    save_camera_calibration(exact_result(cal), rig.core.calibration.calibration_root, active=True)
    rig.core.handle(cmd.ReloadCameraCalibration())
    assert analysis.checks == []  # session.json has no identifier yet
    rig.written()
    cid = _stored_id(rig)
    assert analysis.checks == [cid]
    # A calibration that is not valid: the analysis tells its state too.
    rig.core.handle(cmd.ReloadCameraCalibration("not-there"))
    rig.written()
    assert analysis.checks == [cid, cid]


def test_the_cameras_that_link_the_calibration_start_a_check(tmp_path: Path) -> None:
    """The calibration is active before the session: the link comes with the first camera."""
    cal = synthetic_camera_calibration(
        place(Arrangement(0.25, "toed"), 0.60).rig, calibration_id="cam-1"
    )
    save_camera_calibration(exact_result(cal), tmp_path / "calibrations", active=True)
    rig, analysis = _rig(tmp_path)
    rig.ready()
    for c in ("a", "b"):
        detail = {
            "device": {"name": c, "path": c, "serial": None},
            "settings": rig.frames.settings(c),  # type: ignore[arg-type]
        }
        rig.core.handle(CameraEvent(c, "connected", 5, f"Camera {c} is connected.", detail))  # type: ignore[arg-type]
    rig.written()
    assert analysis.checks == [_stored_id(rig)]  # one check, not one for each camera


@pytest.mark.parametrize("outcome", ["ok", "fail", "error"])
def test_each_session_calibration_result_starts_a_check(tmp_path: Path, outcome: str) -> None:
    """Also a failed one: then no session calibration applies (vision design, section 11.1)."""
    from dataclasses import replace

    from flopshot.synth.calibration import synthetic_session_calibration

    rig, analysis = _rig(tmp_path)
    rig.ready()
    p = place(Arrangement(0.25, "toed"), 0.60)
    scal = synthetic_session_calibration(
        p.geometry, p.rig, calibration_id="cam-1", session_calibration_id="sc-1"
    )
    if outcome == "fail":
        scal = replace(scal, status="fail", reasons=("no_fixture_definition",))

    class Solve:
        calibration = scal
        reference_images = {"a": np.zeros((8, 16), np.uint8)}

        def result_fields(self, _fdef: Any) -> dict[str, Any]:
            return {}

    result: Any = (Solve(), 1, None, {}, None)
    if outcome == "error":
        result = RuntimeError("the solve stopped (test)")
    rig.core.handle(JobDone(TAG_CAL_SOLVE, (rig.core.calibration._state_epoch, 1, result)))
    assert analysis.checks == []
    rig.written()
    assert analysis.checks == [None if outcome == "error" else "cam-1"]


def test_the_session_end_handles_the_state_only_with_the_live_analysis(tmp_path: Path) -> None:
    rig, _ = _rig(tmp_path)
    rig.core._end_dispatch(LiveCalibrationState(NOMINAL), _EndStep.OUTPUT)
    assert _states(rig) == []
    rig.core._end_dispatch(LiveCalibrationState(NOMINAL), _EndStep.CAPTURE)
    assert len(_states(rig)) == 1
    rig.core.analysis = None
    rig.core._end_dispatch(LiveCalibrationState(FULL), _EndStep.CAPTURE)
    assert len(_states(rig)) == 1
