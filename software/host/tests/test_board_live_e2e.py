"""The live view of the calibration board (issue #558) with the simulated controller, the test
cameras and the core with its threads: the events during the cycle, the weak light of a watch flash,
a camera that is lost, and no event after the end."""

from __future__ import annotations

import time
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest
from integration_rig import start_app, usual_switch_interval  # noqa: F401
from test_calibration_arms import CAMERA, FOCUS
from test_calibration_arms_sim import _on, setup  # noqa: F401
from test_core_safety import is_arm_command
from test_tee_integration import _sent, _wait

from flopshot.calibration.board_live import NO_PICTURE
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.runner.simulate import SimSetup

pytestmark = pytest.mark.usefixtures("usual_switch_interval")


def test_the_live_view_with_the_simulated_controller(
    tmp_path: Path,
    setup: SimSetup,  # noqa: F811
) -> None:
    scenes = setup.stream_scenes
    assert scenes is not None
    for scene in scenes.values():  # as dark as on the unit: 7 % of the light of a burst
        assert scene.calibration is not None
        scene.watch = np.rint(scene.calibration * 0.07).astype(np.uint8)
    app, events = start_app(tmp_path, setup)
    try:
        app.command(FOCUS)
        app.command(CAMERA)
        events.wait(out.WatchLightEvent, pred=_on, timeout=20)
        assert not events.of(out.BoardLiveEvent)
        app.command(cmd.StartBoardCapture(pose_s=1.5, start_delay_s=3.0, uncertainty=False))
        events.wait(out.BoardLiveEvent, 8, timeout=20)
        for c in "ab":
            found = events.of(out.BoardLiveEvent, lambda e, c=c: c in e.cameras)
            assert found and all(e.cameras[c].found for e in found), c
        events.wait(out.BoardCaptureEvent, timeout=30, pred=lambda e: e.phase == "move")
        moved = events.of(out.BoardCaptureEvent, lambda e: e.phase == "move")[0].t_ns
        events.wait(out.BoardLiveEvent, 2, timeout=20, pred=lambda e: e.t_ns > moved)

        # The rate, and the age of the pictures.
        live = events.of(out.BoardLiveEvent)
        ages = [(e.t_ns - s.t_ns) / 1e6 for e in live for s in e.cameras.values() if s.t_ns]
        gaps = [(b.t_ns - a.t_ns) / 1e6 for a, b in pairwise(live)]
        print(f"\nLIVE {len(live)} events, median gap {np.median(gaps):.0f} ms,", end=" ")
        print(f"age of a picture median {np.median(ages):.0f} ms, max {max(ages):.0f} ms")
        span_s = (live[-1].t_ns - live[0].t_ns) / 1e9
        assert len(live) - 1 <= 5 * span_s + 1

        # Camera B is lost.
        setup.layers["b"].unplug()
        (lost, *_) = events.wait(
            out.BoardLiveEvent,
            timeout=20,
            pred=lambda e: "b" in e.cameras and e.cameras["b"].reason == NO_PICTURE,
        )
        assert not lost.cameras["b"].found and lost.cameras["b"].view is None

        app.command(cmd.EndBoardCapture(False))
        (end, *_) = events.wait(out.BoardCaptureEvent, pred=lambda e: e.phase == "off")
        _wait(lambda: not setup.server.controller.armed, what="the stop at the end")
        time.sleep(1.0)
        assert max(e.t_ns for e in events.of(out.BoardLiveEvent)) <= end.t_ns
    finally:
        app.end()
    # The live view sends nothing: one arm for the light, and the flash sequences of the poses.
    lines = [c for c in _sent(app) if is_arm_command(c)]
    assert lines[0] == "ready 300" and set(lines[1:]) == {"calframes 1"}
