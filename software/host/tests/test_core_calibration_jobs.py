"""The job runner of the calibration (issue #362): a fixture solve does not stop the check of
the free disk space, and the runner closes at the session end."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from core_rig import FakeFrames, FakeWriter, Rig

from flopshot.calibration.store import save_camera_calibration
from flopshot.core import calibration as core_calibration
from flopshot.core import commands as cmd
from flopshot.core import core as core_module
from flopshot.core import outputs as out
from flopshot.core.clock import AppClock
from flopshot.core.core import Core
from flopshot.storage.disk import GB, Usage
from flopshot.storage.session import Session
from flopshot.storage.writer import WriteResult
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION
from flopshot.synth.study.arrangement import Arrangement, place


def _wait(done: Callable[[], bool], timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while not done():
        if time.monotonic() > end:
            return False
        time.sleep(0.01)
    return True


def test_a_disk_check_is_done_while_a_solve_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "calibration_store"
    calibration = synthetic_camera_calibration(
        place(Arrangement(0.25, "toed"), 0.60).rig, calibration_id="cam-test"
    )
    save_camera_calibration(exact_result(calibration), root, active=True)
    (root / "fixture.json").write_text(json.dumps(DEFAULT_FIXTURE_DEFINITION), encoding="utf-8")
    started, release = threading.Event(), threading.Event()

    def slow_solve(*_args: Any, **_kwargs: Any) -> Any:
        started.set()
        release.wait(30.0)
        raise RuntimeError("the solve of the test ends")

    monkeypatch.setattr(core_calibration, "solve_fixture", slow_solve)
    free = [100 * GB]
    before = set(threading.enumerate())
    session = Session.create(tmp_path / "data", "test")
    events: list[Any] = []
    # The job runners of the app (threads), not the manual runners of the core rig.
    core = Core(
        session=session,
        clock=AppClock(),
        link=None,
        frames=FakeFrames({"a": "trigger", "b": "trigger"}),
        writer=FakeWriter(session),
        listeners=[events.append],
        disk_usage=lambda _path: Usage(1000 * GB, 1000 * GB - free[0], free[0]),
        calibration_root=root,
    )

    def disk_levels() -> list[str]:
        return [e.level for e in list(events) if isinstance(e, out.DiskStatusEvent)]

    core.start()
    try:
        assert _wait(lambda: disk_levels() == ["ok"])  # the check of the session start
        models = (calibration.cameras["a"], calibration.cameras["b"])
        a, b = (np.zeros((m.height_px, m.width_px), np.uint8) for m in models)
        core.put(cmd.RunSessionCalibration(frames_a=(a,), frames_b=(b,)))
        assert started.wait(10.0), [e.text for e in events if isinstance(e, out.Message)]
        free[0] = 5 * GB
        core.put(WriteResult("shot", 1, True, None, None, 0.1))  # a record: a disk check
        assert _wait(lambda: disk_levels() == ["ok", "low"])
        assert not release.is_set()  # the solve still runs
    finally:
        release.set()
        core.put(cmd.EndSession())
        assert core.join(20.0)
        session.close()
    # No thread stays.
    assert _wait(lambda: not [t for t in threading.enumerate() if t not in before])


@pytest.mark.parametrize("fails", [False, True])
def test_the_calibration_runner_closes_at_the_session_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    """After the runner of the disk, in the same 5 s, also when a step of the end fails. The
    close of the disk runner takes 3 s of a clock of the test: 2 s stay for the calibration."""
    rig = Rig(tmp_path)
    now = [100.0]
    monkeypatch.setattr(core_module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    closed: list[tuple[str, float | None]] = []

    def note(name: str, jobs: Any) -> None:
        real_close = jobs.close

        def close(timeout: float | None = None) -> None:
            closed.append((name, timeout))
            if name == "disk":
                now[0] += 3.0
            real_close(timeout)

        jobs.close = close

    note("disk", rig.core._disk_jobs)
    note("calibration", rig.core._calibration_jobs)
    if fails:

        def bad(limit_s: float) -> None:
            raise OSError("a step failed (test)")

        rig.core.analysis = object()  # type: ignore[assignment]  # only "on" counts
        rig.core._finish_live_analysis = bad  # type: ignore[method-assign]
        with pytest.raises(OSError):
            rig.core.end_session()
    else:
        rig.core.end_session()
    assert closed == [("disk", 5.0), ("calibration", 2.0)]
