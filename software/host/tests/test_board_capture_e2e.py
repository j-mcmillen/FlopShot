"""The camera calibration with the flashes (issue #528), as a script or the window drives it: the
real core with its threads, the simulated controller and the test cameras in stream mode. Each
pose is a synthetic picture of the board. The time for each pose is shorter than for a person; the
limit of the simulated firmware (16 flash sequences in 60 s) is higher for the same reason, and that
of the core too."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from core_rig import tee_problems
from integration_rig import start_app, usual_switch_interval  # noqa: F401
from test_calibration_calframes_e2e import SHUTTERS, turn_cameras
from test_core_arm_sim import push_ready
from test_core_safety import is_arm_command
from test_tee_integration import _sent, _wait

from flopshot.calibration.store import get_active_calibration_result
from flopshot.cameras.test_layer import ReaderFrames
from flopshot.core import board_capture, flash_limit
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.sim import calframes
from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig
from flopshot.teewatch.types import TeeWatchConfig, TeeZone

pytestmark = pytest.mark.usefixtures("usual_switch_interval")

POSES = 14
#: The most tries of a pose.
TRIES = 4
Images = dict[str, np.ndarray]


@pytest.fixture(scope="module")
def pictures() -> list[Images]:
    poses = board_poses(POSES, seed=3)
    return [images for _, images in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)]


@pytest.fixture(params=[None, 180])
def setup(
    request: pytest.FixtureRequest, pictures: list[Images], monkeypatch: pytest.MonkeyPatch
) -> Iterator[SimSetup]:
    """The usual frames, and those of the camera reader with a turn (issue #603)."""
    monkeypatch.setattr(calframes, "CAL_WINDOW_MAX", 2 * TRIES * POSES)
    monkeypatch.setattr(flash_limit, "FLASH_MAX", 2 * TRIES * POSES)
    reader = None if request.param is None else ReaderFrames()
    s = make_sim_setup(
        seed=13, stream=SHUTTERS, calibration_images=pictures[0], proto=9, reader=reader
    )
    if request.param:
        turn_cameras(s)
    yield s
    s.close()


def test_the_focus_step_then_the_camera_calibration(
    tmp_path: Path, setup: SimSetup, pictures: list[Images], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(board_capture, "POSE_MIN_S", 1.0)
    monkeypatch.setattr(board_capture, "HOLD_S", 0.4)
    scenes = setup.stream_scenes
    assert scenes is not None
    app, events = start_app(tmp_path, setup)
    try:
        zones = {c: TeeZone(640.0, 600.0, 30.0) for c in ("a", "b")}
        app.command(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones)))  # type: ignore[arg-type]
        events.wait(out.TeeEvent, pred=lambda e: e.enabled)
        for c, scene in scenes.items():
            scene.watch = (pictures[0][c] * 0.3).astype(np.uint8)
        push_ready(app)
        assert app.core is not None
        core = app.core
        _wait(lambda: core.tee.gate == "closed" and core.tee.flash_ok is True, what="the watch")

        app.command(cmd.SetFocusStep(True))
        for c in "ab":
            (first, *_) = events.wait(
                out.FocusEvent, 2, timeout=20, pred=lambda e, c=c: c in e.cameras
            )
            assert first.cameras[c].source == "board" and first.cameras[c].value > 0
        for scene in scenes.values():
            scene.watch = None  # from here, the light of one flash on the board of the pose

        app.command(cmd.StartBoardCapture(pose_s=1.5, start_delay_s=0.5, uncertainty=False))
        poses = good = 0

        def still(e: out.BoardCaptureEvent) -> bool:
            return e.phase == "still" and e.poses == poses

        events.wait(out.BoardCaptureEvent, timeout=20, pred=still)
        for images in pictures:
            # On a busy computer the cameras lose frames, and a pose without the complete light of
            # a burst is not used: show the board again, as a person does.
            for _ in range(TRIES):
                for c, scene in scenes.items():
                    scene.calibration = images[c]
                poses += 1
                (event, *_) = events.wait(out.BoardCaptureEvent, timeout=20, pred=still)
                if event.pictures > good:
                    good = event.pictures
                    break
        app.command(cmd.EndBoardCapture(True))
        (done,) = events.wait(
            out.BoardCaptureEvent, timeout=60, pred=lambda e: e.phase in ("done", "failed")
        )
        assert done.phase == "done", done.text
        result = get_active_calibration_result(core.calibration.calibration_root)
        assert result is not None and result.calibration_id == done.calibration_id
        assert result.stereo is not None
        assert result.stereo.baseline_m == pytest.approx(0.25, abs=0.002)
        assert core.calibration.camera_calibration is not None
        assert setup.server.controller.armed and tee_problems(events) == []
    finally:
        app.end()
    # One arm of the user, the flash sequences, and nothing that opens the ball gate.
    lines = [c for c in _sent(app) if is_arm_command(c)]
    assert lines[0] == "ready 300" and set(lines[1:]) == {"calframes 1"}
    # The end can come after a burst of the next pose.
    assert 0 <= len(lines) - 1 - 2 * done.poses <= 1
    # The settings of the bursts, and those of before at the end.
    sent = [c for c in _sent(app) if c.startswith("set cal_flash")]
    assert sent[:2] == ["set cal_flash_count 4", "set cal_flash_period_us 450"]
    assert sent[2:] == ["set cal_flash_count 8", "set cal_flash_period_us 1500"]
